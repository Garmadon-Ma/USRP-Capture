import json
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import time
from pathlib import Path
import numpy as np
import pytest
from usrp_studio import qt_compat
from PySide6 import QtWidgets,QtCore,QtGui
from usrp_studio import gui
from usrp_studio.plan import Plan


@pytest.fixture(scope='module')
def app():
    app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt_compat.configure_fonts()
    app.setStyle('Fusion')
    yield app


@pytest.fixture
def window(app,tmp_path,monkeypatch):
    monkeypatch.setattr(gui,'app_folder',lambda:tmp_path)
    window=gui.MainWindow()
    window.backend.setCurrentIndex(0)
    window.messages=[]
    window.message=window.messages.append
    window.show()
    app.processEvents()
    yield window
    window.close()
    app.processEvents()


def test_all_pages_render_and_plan_edits_apply(app,window,tmp_path):
    assert window.windowTitle()=="USRP 采集"
    assert window.task_table.rowCount()==0
    assert window.last_data is None
    assert '等待接收' in window.preview_source.text()
    for index in range(window.pages.count()):
        window.switch_page(index)
        app.processEvents()
        assert window.pages.currentIndex()==index
        assert window.grab().save(str(tmp_path/f'page_{index}.png'))
    window.restore_standard()
    assert window.task_table.rowCount()==360
    window.rate_input.multiple_edit.setText('20k')
    window.repetitions.setValue(2)
    window.duration.setValue(.1)
    window.apply_plan()
    assert window.task_table.rowCount()==24
    assert window.plan.duration==.1
    assert not window.messages


def test_single_condition_uses_one_modulation_and_an_editable_rate(app,window):
    assert window._acquisition_mode=='single'
    combo=window.format_choice.single_combo
    for i in range(combo.count()):
        combo.setCurrentIndex(i)
        assert window.read_plan().modulations==[combo.currentData()]
    window.rate_input.single_spin.setValue(250)
    plan=window.read_plan()
    assert plan.rates==[250000] and len(plan.tasks())==1
    assert not hasattr(window,'monitor_rate') and not hasattr(window,'monitor_modulation')


def test_mode_switch_keeps_settings_cards_and_rate_in_place(app,window):
    window.switch_page(window.settings_index)
    page=window.pages.widget(window.settings_index).widget()
    assert not any(edit.placeholderText()=='计划名称' for edit in page.findChildren(QtWidgets.QLineEdit))

    def geometry():
        for _ in range(4):
            app.processEvents()
        cards={title.text():title.parentWidget().geometry().getRect()
               for title in page.findChildren(QtWidgets.QLabel,'CardTitle')}
        assert cards['信号'][1::2]==cards['采集'][1::2]
        assert abs(cards['信号'][2]-cards['采集'][2])<=1
        wave_fields=[c.geometry().getRect() for c in window._numbers[3:]]
        return cards,window.rate_input.geometry().getRect(),wave_fields

    for size in ((1480,960),(1080,700),(1720,1040)):
        window.resize(*size)
        single=geometry()
        window.scan_mode_button.click()
        assert window.scan_mode_button.text()=='导入任务'
        assert not window.format_choice.values() and not window.rate_input.multiple_edit.text()
        assert not window.distance_editor.rows
        assert all(not c.text().strip() and not c.isEnabled() for c in window._numbers)
        assert not window.apply_button.isEnabled()
        assert geometry()==single
        assert all(control.isVisible() for control in window.format_choice.multiple.values())
        window.single_mode_button.click()
        assert window.read_plan().name=='添加任务'
        assert geometry()==single
        assert window.format_choice.single_combo.isVisible()


def test_import_rate_units_and_edit_round_trip(app,window):
    window.restore_standard()
    edit=window.rate_input.multiple_edit
    assert edit.text()=='20.000 kS/s, 400.000 kS/s, 1000.000 kS/s'
    assert window.read_plan().rates==[20000,400000,1000000]
    edit.setText('20000，400k；1 MS/s 312.500 kS/s')
    edit.editingFinished.emit()
    assert edit.text()=='20.000 kS/s, 400.000 kS/s, 1000.000 kS/s, 312.500 kS/s'
    assert window.read_plan().rates==[20000,400000,1000000,312500]
    window.set_acquisition_mode('single')
    window.set_acquisition_mode('scan')
    assert window.read_plan().rates==[20000,400000,1000000,312500]
    window.clear_plan()
    assert edit.text()=='' and edit.placeholderText()=='kS/s'


def test_waveform_stable_for_import_and_extra_distances(app,window):
    window.switch_page(window.settings_index)
    editor=window.distance_editor
    def geometry():
        for _ in range(5):app.processEvents()
        return [c.geometry().getRect() for c in (window.carrier.parentWidget(),*window._numbers[3:])]
    for size in ((1080,700),(1480,960),(1720,1040)):
        window.resize(*size)
        single=geometry()
        window.restore_standard()
        assert geometry()==single
        for _ in range(3):editor.add_button.click()
        assert geometry()==single
        bar=editor.scroll.verticalScrollBar()
        assert bar.value()==bar.maximum()>0
        window.single_mode_button.click()
        assert geometry()==single
        window.scan_mode_button.click()
        assert geometry()==single
        assert len(editor.rows)==5 and bar.value()==0
        window.single_mode_button.click()


def test_batch_scan_uses_entered_rates_and_returns_to_single_condition(app,window):
    window.apply_plan()
    window._load_import(Plan(rates=[400000],modulations=['QPSK'],distances=[1],repetitions=1))
    for i,control in enumerate(window.format_choice.multiple.values()):control.setChecked(i<2)
    window.rate_input.multiple_edit.setText('20k, 500k')
    window.distance_editor.add_row(distance=2.5)
    assert len(window.read_plan().tasks())==8
    window.set_acquisition_mode('single')
    assert window.task_table.rowCount()==1
    plan=window.read_plan()
    assert len(plan.modulations)==len(plan.rates)==len(plan.distances)==1
    window.restore_standard()
    assert window._acquisition_mode=='scan' and window.task_table.rowCount()==360


def test_clear_imported_plan_returns_to_empty_and_requires_import(app,window,tmp_path,monkeypatch):
    path=tmp_path/'plan.json'
    imported=Plan(name='导入计划',rates=[400000,1000000],modulations=['QPSK'],distances=[1],
                  repetitions=1,gains={'1':{'tx':12,'rx':5}})
    content=json.dumps(imported.to_dict())
    path.write_text(content,encoding='utf-8')
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args: (str(path),'JSON'))
    window.import_plan()
    assert window.task_table.rowCount()==2
    assert window.read_plan().name==imported.name
    exported=tmp_path/'exported.json'
    monkeypatch.setattr(QtWidgets.QFileDialog,'getSaveFileName',lambda *args:(str(exported),'JSON'))
    window.export_plan()
    assert json.loads(exported.read_text(encoding='utf-8-sig'))['name']==imported.name
    window.stop_button.setEnabled(True)
    window.clear_plan()
    assert window.task_table.rowCount()==2
    assert '请先停止' in window.messages.pop()
    window.stop_button.setEnabled(False)

    window.clear_plan_button.click()
    assert window.plan is None and window.task_table.rowCount()==0
    assert window.progress_text.text()=='0 / 0'
    assert not window.start_button.isEnabled()
    assert window.monitor_button.isEnabled()
    assert all(not c.text().strip() for c in window._numbers)
    assert not window.distance_editor.rows
    with pytest.raises(ValueError,match='导入'):window.read_plan()
    assert path.read_text(encoding='utf-8')==content
    window.start_plan()
    assert window.controller is None
    assert '请先导入' in window.messages.pop()

    window.set_acquisition_mode('single')
    assert window.plan is None and window.task_table.rowCount()==0
    window.apply_plan()
    assert window.task_table.rowCount()==1 and window.start_button.isEnabled()
    window.clear_plan()
    window.import_plan()
    assert window.task_table.rowCount()==2 and window.start_button.isEnabled()




def test_custom_distance_and_gain_rows_round_trip_without_presets(app,window):
    controls=window.distance_editor.rows[0]
    controls['tx'].setValue(12);controls['rx'].setValue(5);controls['distance'].setValue(2.5)
    plan=window.read_plan()
    assert plan.distances==[2.5] and plan.gains['2.5']=={'tx':12,'rx':5}
    window.distance_editor.add_row(distance=7.2,gains={'tx':8,'rx':3})
    window.plan=Plan.from_dict(window.read_plan().to_dict());window._populate_plan()
    plan=window.read_plan()
    assert plan.distances==[2.5,7.2] and plan.gains['7.2']=={'tx':8,'rx':3}
    second=window.distance_editor.rows[1]
    second['distance'].setValue(2.5)
    with pytest.raises(ValueError,match='重复'):window.read_plan()
    window.distance_editor.remove_row(second)
    assert window.read_plan().distances==[2.5]


@pytest.mark.parametrize('invalid',['','0','-1, 2','20k, 20000','hello','12345'])
def test_invalid_entered_rate_lists_are_rejected(app,window,invalid):
    window.restore_standard();window.rate_input.multiple_edit.setText(invalid)
    with pytest.raises(ValueError):window.read_plan()


def test_custom_distance_runs_through_capture_and_distance_confirmation(app,window):
    configure_small_plan(window,duration=.02)
    window.distance_editor.rows[0]['distance'].setValue(2.5)
    window.clear_plan();window.apply_plan()
    confirmed=[]
    def event(value):
        if value['kind']=='state' and value['state']=='distance':
            confirmed.append(value['distance']);window.pause_resume()
    window.bridge.event.connect(event)
    window.start_plan();wait_for_plan(app,window)
    assert window.controller.state=='completed' and confirmed==[2.5]
    assert window.result_rows[0]['task']['distance']==2.5
    assert not window.messages


def test_queue_append_preserves_groups_through_execution(app,window):
    window.switch_page(window.settings_index)
    assert not window.task_table.rowCount() and not window.start_button.isEnabled()
    assert window.settings_table.model() is window.task_table.model()
    window.rate_input.single_spin.setValue(20)
    window.duration.setValue(.02)
    window.settle.setValue(.01)
    window.repetitions.setValue(2)
    first=window.distance_editor.rows[0]
    first['tx'].setValue(12)
    first['rx'].setValue(5)
    window.apply_button.click()
    assert window.pages.currentIndex()==window.settings_index
    assert window.task_table.rowCount()==2
    assert window.task_table.item(1,4).text()=='2/2'
    window.rate_input.single_spin.setValue(400)
    window.duration.setValue(.03)
    window.settle.setValue(.02)
    window.repetitions.setValue(1)
    window.format_choice.single_combo.setCurrentText('BPSK')
    first['tx'].setValue(7)
    window.distance_editor.add_button.click()
    second=window.distance_editor.rows[1]
    second['distance'].setValue(2.5)
    second['rx'].setValue(3)
    window.apply_button.click()
    assert window.task_table.rowCount()==4 and window.task_table.item(2,4).text()=='1/1'
    expected=window.plan.tasks()
    assert [t['task_id'] for t in expected]==[f'task_{i:04d}' for i in range(1,5)]
    assert [(t['modulation'],t['rate'],t['distance'],t['gains']['tx'],t['gains']['rx'],
             t['settle_seconds'],t['duration']) for t in expected]==[
        ('QPSK',20000,1,12,5,.01,.02),('QPSK',20000,1,12,5,.01,.02),
        ('BPSK',400000,1,7,5,.02,.03),('BPSK',400000,2.5,7,3,.02,.03)]
    second['remove'].click()
    first['remove'].click()
    assert not window.distance_editor.rows
    window.apply_button.click()
    assert '距离' in window.messages.pop() and window.plan.tasks()==expected
    confirmed=[]
    def event(value):
        if value['kind']=='state' and value['state']=='distance':
            confirmed.append(value['distance']);window.pause_resume()
    window.bridge.event.connect(event)
    window.switch_page(window.dashboard_index)
    window.start_button.click()
    wait_for_plan(app,window)
    assert confirmed==[1,2.5]
    for record in window.result_rows[:2]:
        assert [p.name for p in Path(record['folder']).glob('*.npy')]==['baseband_20k.npy']
    assert [row['task'] for row in window.result_rows]==expected
    assert window.controller.state=='completed' and not window.messages
    model=window.settings_table.model()
    assert all(model.index(i,7).data()=='100%' for i in range(4))


def click_task_cell(app,window,row,column=None):
    from PySide6.QtTest import QTest
    view=window.settings_table
    col=window.REMOVE_COLUMN if column is None else column
    model_index=view.model().index(row,col)
    assert model_index.isValid() and not view.isColumnHidden(col)
    view.scrollTo(model_index)
    app.processEvents()
    pos=view.visualRect(model_index).center()
    assert view.indexAt(pos)==model_index
    QTest.mouseClick(view.viewport(),QtCore.Qt.MouseButton.LeftButton,pos=pos)
    app.processEvents()


def test_remove_manual_row_keeps_draft_and_other_groups(app,window):
    window.switch_page(window.settings_index)
    window.repetitions.setValue(3)
    window.apply_button.click()
    window.repetitions.setValue(1)
    window.format_choice.single_combo.setCurrentText('BPSK')
    window.apply_button.click()
    window.duration.setValue(4)
    assert window.task_table.isColumnHidden(window.REMOVE_COLUMN)
    click_task_cell(app,window,1,2)
    assert window.task_table.rowCount()==4
    click_task_cell(app,window,1)
    assert window.duration.value()==4
    assert [t['modulation'] for t in window.plan.tasks()]==['QPSK','QPSK','BPSK']
    assert [window.task_table.item(i,4).text() for i in range(3)]==['1/2','2/2','1/1']
    assert [window.task_table.item(i,0).text() for i in range(3)]==['1','2','3']
    assert window.stat_values[0].text()=='3' and '60 秒' in window.plan_summary.text()
    window.stop_button.setEnabled(True)
    click_task_cell(app,window,2)
    assert window.task_table.rowCount()==3 and '停止' in window.messages.pop()
    window.stop_button.setEnabled(False)
    for row in (2,0,0):
        click_task_cell(app,window,row)
    assert not window.task_table.rowCount() and window.plan is None
    assert not window.start_button.isEnabled() and not window.export_button.isEnabled()
    window.apply_button.click()
    assert window.plan.tasks()[0]['duration']==4 and not window.messages


def test_remove_imported_condition_survives_export_and_execution(app,window,tmp_path,monkeypatch):
    window.switch_page(window.settings_index)
    window.apply_button.click()
    manual=window.plan.tasks()
    original=Plan(rates=[20000,400000],modulations=['BPSK','16QAM'],distances=[1],
                  repetitions=2,settle_seconds=0,duration=.02)
    source=tmp_path/'original.json'
    content=json.dumps(original.to_dict())
    source.write_text(content)
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(source),'JSON'))
    window.scan_mode_button.click()
    window.import_button.click()
    window.duration.setValue(.03)
    for row in (2,2,4):
        click_task_cell(app,window,row)
    expected=[(20000,'BPSK',1),(20000,'BPSK',2),(400000,'BPSK',1),
              (400000,'BPSK',2),(400000,'16QAM',1)]
    assert window._reps==[2,2,2,2,1] and window.duration.value()==.03
    assert all(t['duration']==.03 for t in window.plan.tasks())
    assert window.read_plan().tasks()==window.plan.tasks()
    window.apply_button.click()
    window.single_mode_button.click()
    assert window.plan.tasks()==manual
    window.scan_mode_button.click()
    out=tmp_path/'edited.json'
    monkeypatch.setattr(QtWidgets.QFileDialog,'getSaveFileName',lambda *args:(str(out),'JSON'))
    window.export_button.click()
    assert source.read_text()==content
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(out),'JSON'))
    window.import_button.click()
    tasks=window.plan.tasks()
    assert [(t['rate'],t['modulation'],t['repetition']) for t in tasks]==expected
    assert [t['task_id'] for t in tasks]==[f'task_{i:04d}' for i in range(1,6)]
    window.bridge.event.connect(lambda e:window.pause_resume() if e.get('state')=='distance' else None)
    window.start_plan()
    wait_for_plan(app,window)
    assert window.controller.state=='completed'
    assert [row['task'] for row in window.result_rows]==tasks
    assert not window.messages


def test_remove_group_in_import_maintains_selected_editor(app,window):
    window.switch_page(window.settings_index)
    window._load_import(gui.PlanQueue([Plan(rates=[400000],distances=[1],modulations=[mod],repetitions=1,duration=i)
                                       for i,mod in enumerate(['QPSK','16QAM','BPSK'],1)]))
    click_task_cell(app,window,1,1)
    window.alpha.setValue(.3)
    click_task_cell(app,window,0)
    assert window._import_index==0 and window.alpha.value()==.3
    assert window.format_choice.values()==['16QAM']
    click_task_cell(app,window,0)
    assert window.format_choice.values()==['BPSK'] and window.task_table.rowCount()==1
    click_task_cell(app,window,0)
    assert window.plan is None and not window.task_table.rowCount()
    assert not window.format_choice.values() and not hasattr(window,'group_picker')
    assert not window.messages


def test_multiple_group_import_export_and_mode_isolation(app,window,tmp_path,monkeypatch):
    window.switch_page(window.settings_index)
    window.apply_button.click()
    window.format_choice.single_combo.setCurrentText('64QAM')
    window.rate_input.single_spin.setValue(1000)
    window.distance_editor.rows[0]['distance'].setValue(5)
    window.apply_button.click()
    manual=window.plan.tasks()
    path=tmp_path/'queue.json'
    monkeypatch.setattr(QtWidgets.QFileDialog,'getSaveFileName',lambda *args:(str(path),'JSON'))
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(path),'JSON'))
    window.export_button.click()
    assert Plan.from_dict(json.loads(path.read_text(encoding='utf-8-sig'))).tasks()==manual
    window.scan_mode_button.click()
    assert window.plan is None and not window.settings_table.model().rowCount()
    window.import_button.click()
    assert window.plan.tasks()==manual and not hasattr(window,'group_picker')
    click_task_cell(app,window,1,1)
    assert window.format_choice.values()==['64QAM'] and window.rate_input.values()==[1000000]
    assert all(c.text() and c.isEnabled() for c in window._numbers)
    window.distance_editor.add_button.click()
    window.distance_editor.rows[-1]['tx'].setValue(9)
    window.apply_button.click()
    assert [t['distance'] for t in window.plan.tasks()]==[1,5,6]
    assert window.plan.tasks()[-1]['gains']['tx']==9
    window.distance_editor.rows[0]['remove'].click()
    window.apply_button.click()
    imported=window.plan.tasks()
    assert [t['distance'] for t in imported]==[1,6]
    window.single_mode_button.click()
    assert window.plan.tasks()==manual and window.read_plan().distances==[5]
    window.scan_mode_button.click()
    assert window.plan.tasks()==imported and window.read_plan().distances==[6]
    assert not window.messages
    path.write_text('{}')
    window.import_button.click()
    assert '导入失败' in window.messages.pop() and window.plan.tasks()==imported
    window.clear_plan_button.click()
    assert not window.distance_editor.rows and not window.format_choice.values()
    assert not window.rate_input.multiple_edit.text() and not hasattr(window,'group_picker')
    window.single_mode_button.click()
    assert window.plan.tasks()==manual


def test_import_cancel_and_single_file_remain_in_import_tab(app,window,tmp_path,monkeypatch):
    window.scan_mode_button.click()
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:('',''))
    window.import_button.click()
    assert window.plan is None and all(not c.text() for c in window._numbers)
    path=tmp_path/'example.json'
    p=Plan(rates=[400000],modulations=['BPSK'],distances=[1],repetitions=3,duration=2)
    path.write_text(json.dumps({'plan':p.to_dict()}))
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(path),'JSON'))
    window.import_button.click()
    assert window.scan_mode_button.isChecked() and window.repetitions.value()==3
    assert window.duration.value()==2 and window.task_table.rowCount()==3
    assert window.rate_input.multiple_edit.text()==window.rate_input.single_spin.text()=='400.000 kS/s'
    assert window.distance_editor.rows[0]['distance'].value()==1
    assert not window.messages


def test_gui_runs_network_demo_end_to_end(app,window):
    capture_buttons=[]
    def observed(event):
        if event['kind']=='state' and event['state']=='capturing':
            capture_buttons.append(window.pause_button.toolTip())
    window.bridge.event.connect(observed)
    window.run_demo()
    assert window.pages.currentIndex() == window.dashboard_index
    assert not window.pages.widget(window.settings_index).isEnabled()
    assert not window.pages.widget(window.devices_index).isEnabled()
    assert window.stop_button.isEnabled() and window.pause_button.isEnabled()
    deadline=time.monotonic()+35
    while time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.02)
        if window.controller and window.controller.thread and not window.controller.thread.is_alive():
            app.processEvents()
            break
    assert window.controller.state=='completed'
    assert window.completed_count==18
    assert window.result_table.rowCount()==18
    assert window.total_progress.value()==1000
    assert window.start_button.isEnabled()
    assert window.pages.widget(window.settings_index).isEnabled()
    assert window.pages.widget(window.devices_index).isEnabled()
    assert not window.messages
    assert len(capture_buttons)==18 and set(capture_buttons)=={'暂停'}
    window.switch_page(window.data_index)
    window.open_result(0,0)
    assert window.pages.currentIndex() == window.dashboard_index
    assert '文件预览' in window.preview_source.text()
    assert not window.messages


def wait_for_plan(app,window,timeout=30):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        app.processEvents()
        if window.controller and not window.is_running():
            app.processEvents()
            return
        time.sleep(.01)
    pytest.fail(f'GUI plan did not finish: state={getattr(window.controller,"state",None)}, messages={window.messages}, log={window.log_view.toPlainText()[-1800:]}')


def configure_small_plan(window,duration=.1,all_formats=False):
    window.plan=Plan(distances=[1],repetitions=1,duration=duration,
        modulations=Plan().modulations if all_formats else ['QPSK'],
        rates=[20000,400000,1000000] if all_formats else [20000])
    window._populate_plan()
    window.settle.setValue(.05)


def test_received_blocks_refresh_all_views_and_stop_freezes_last_frame(app,window):
    task=Plan(rates=[400000],modulations=['QPSK'],distances=[1],repetitions=1).tasks()[0]
    n=np.arange(8192)
    first=.1*np.exp(2j*np.pi*10000*n/400000)
    second=.2*np.exp(2j*np.pi*30000*n/400000)
    for index,data in enumerate((first,second),1):
        window.handle_event({'kind':'preview','data':data,'rate':400000,'task':task,'source':'实时接收'})
        np.testing.assert_array_equal(window.signal_views.i_curve.getData()[1],data[:400].real)
        np.testing.assert_array_equal(window.signal_views.q_curve.getData()[1],data[:400].imag)
        assert not len(window.signal_views.scatter.data)
        assert window.signal_views.constellation_title.text() == '星座图'
        freq,power=window.signal_views.spectrum.getData()
        assert abs(freq[np.argmax(power)]-(10 if index==1 else 30))<.2
        assert f'第{index}帧' in window.preview_source.text()
        assert '实时接收' in window.preview_source.text()
    window.handle_event({'kind':'finished','state':'stopped'})
    assert '最后一帧已冻结' in window.preview_source.text()
    np.testing.assert_array_equal(window.last_data,second)
    assert not window.receive_live


def test_signal_axes_follow_new_frames_and_ignore_wheel_on_plot_and_axes(app,window,monkeypatch):
    views=window.signal_views
    from usrp_studio.recovery import RecoveryResult
    # Isolate autorange from the receiver's gain normalization.
    monkeypatch.setattr("usrp_studio.gui.recover_constellation",
                        lambda data,rate,task: RecoveryResult(symbols=data[::16], locked=True))
    rng=np.random.default_rng(17)
    task=window.read_plan().tasks()[0]

    def update(count,amplitude,rate):
        data=amplitude*(rng.normal(size=count)+1j*rng.normal(size=count))
        views.update_data(data,rate,task)
        for _ in range(5):app.processEvents()
        return np.array([plot.viewRange() for plot in views.plots])

    small=update(128,.002,20000)
    large=update(8192,.2,1000000)
    assert large[0,0,1]>small[0,0,1]*2  # Time axis follows displayed samples.
    assert np.ptp(large[0,1])>np.ptp(small[0,1])*20
    assert np.ptp(large[1,1])>np.ptp(small[1,1])*20
    assert np.ptp(large[2,0])>np.ptp(small[2,0])*20  # Frequency follows rate.
    assert large[2,1,0]>-130  # No fixed -140 dB fill baseline holding Y open.
    for plot in views.plots:
        before=np.array(plot.viewRange())
        item=plot.getPlotItem()
        for region in (item.getViewBox(),item.getAxis('bottom'),item.getAxis('left')):
            pos=plot.mapFromScene(region.sceneBoundingRect().center())
            wheel=QtGui.QWheelEvent(QtCore.QPointF(pos),
                QtCore.QPointF(plot.viewport().mapToGlobal(pos)),QtCore.QPoint(),
                QtCore.QPoint(0,120),QtCore.Qt.MouseButton.NoButton,
                QtCore.Qt.KeyboardModifier.NoModifier,QtCore.Qt.ScrollPhase.NoScrollPhase,False)
            app.sendEvent(plot.viewport(),wheel)
            app.processEvents()
            np.testing.assert_allclose(plot.viewRange(),before)
    smaller=update(128,.002,20000)
    assert np.ptp(smaller[0,1])<np.ptp(large[0,1])/20
    assert np.ptp(smaller[1,1])<np.ptp(large[1,1])/20
    assert np.ptp(smaller[2,0])<np.ptp(large[2,0])/20


def test_live_receive_stall_is_labelled_and_file_cannot_replace_live_data(app,window,monkeypatch):
    task=window.read_plan().tasks()[0]
    data=np.ones(1024,dtype=complex)*.1
    window.handle_event({'kind':'preview','data':data,'rate':20000,'task':task,'source':'实时接收'})
    window.last_receive_update=time.monotonic()-2
    window.update_clock()
    assert '暂未收到新数据' in window.preview_source.text()
    monkeypatch.setattr(window,'is_running',lambda:True)
    window.preview_file()
    assert window.messages and '请先停止采集' in window.messages[-1]
    np.testing.assert_array_equal(window.last_data,data)


def wait_for_simulation(app,window,timeout=8):
    deadline=time.monotonic()+timeout
    while window.simulation is not None and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert window.simulation is None and not window.is_running()


def test_qpsk_simulation_previews_and_exports_without_plan_or_radio(app,window,tmp_path,monkeypatch):
    window.backend.setCurrentIndex(window.backend.findData('ni'))
    window._probe_timer.stop()
    def unexpected(*args,**kwargs):
        pytest.fail('A local simulation should not start a hardware or network session')
    monkeypatch.setattr(window,'_single_pc_client',unexpected)
    monkeypatch.setattr(window,'current_client',unexpected)
    monkeypatch.setattr(gui,'discover_devices',unexpected)
    window.segments.root=tmp_path
    window.duration.setValue(2)
    window.local_button.click()
    for _ in range(3):app.processEvents()
    assert window.simulation_button.x()>window.local_button.x()
    window.simulation_button.click()
    assert window.simulation is not None and window.is_running()
    assert not window.local_button.isChecked() and not window.local_button.isEnabled()
    assert window.simulation_button.text()=='停止模拟' and window.stop_button.isEnabled()
    assert not window.start_button.isEnabled() and not window.monitor_button.isEnabled()
    assert window.current_title.text()=='QPSK 模拟采集'
    assert window.plan is None and window.controller is None
    wait_for_simulation(app,window)
    window._probe_timer.stop()
    assert window.backend.currentData()=='ni' and window.local_run_server is None
    assert window.receive_frame_count>1 and window.last_rate==400000
    assert window.last_task['modulation']=='QPSK' and window.signal_views.last_recovery.locked
    assert len(window.signal_views.scatter.data)>100
    for curve in (window.signal_views.i_curve,window.signal_views.q_curve,window.signal_views.spectrum):
        assert len(curve.getData()[1])>0
    assert window.simulation_button.text()=='模拟采集' and window.local_button.isEnabled()
    assert not window.stop_button.isEnabled() and not window.start_button.isEnabled()
    assert window.result_table.rowCount()==1 and window.result_table.currentRow()==0
    assert window.result_table.item(0,1).text()=='QPSK' and window.result_table.item(0,5).text()=='仿真'
    folder=Path(window.result_rows[0]['folder'])
    assert folder.is_relative_to(tmp_path/'captures'/'SIMULATION')
    receipt=json.loads((folder/'receipt.json').read_bytes())
    assert receipt['status']=='success' and receipt['metadata']['simulated']
    src=folder/receipt['metadata']['baseband_filename']
    values=np.load(src)
    assert values.shape==(800000,) and values.dtype==np.complex64 and np.isfinite(values).all()
    window.switch_page(window.data_index)
    for kind,panel in window.exports.items():
        assert panel['source'].text()==str(src)
        panel['directory'].setText(str(tmp_path/'out'))
        panel['action'].click()
        deadline=time.monotonic()+12
        while window.busy and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.01)
        assert not window.busy and '已导出 800,000 点' in window.data_status.text()
        output=tmp_path/'out'/f'{src.stem}.{kind}'
        if kind=='npy':
            np.testing.assert_array_equal(np.load(output),values)
        else:
            data=np.loadtxt(output,delimiter=',',skiprows=1,dtype=np.float32)
            np.testing.assert_array_equal(data[:,0],values.real)
            np.testing.assert_array_equal(data[:,1],values.imag)
    window.open_result(0,0)
    assert window.last_task['modulation']=='QPSK' and window.last_rate==400000
    assert not window.messages


def test_simulation_uses_current_settings_and_exports_baseband(app,window,tmp_path):
    (tmp_path/'connection_profile.json').write_text(json.dumps({'save_hardware':True}))
    window._load_profile()
    assert 'save_hardware' not in window.profile_values()
    assert not any('重采样前' in b.text() for b in window.findChildren(QtWidgets.QCheckBox))
    window.rate_input.single_spin.setValue(20)
    window.duration.setValue(.45)
    window.format_choice.single_combo.setCurrentText('16QAM')
    window.simulation_button.click()
    wait_for_simulation(app,window)
    assert window.plan is None and not window.messages
    assert window.last_rate==20000 and window.last_task['duration']==.45
    assert window.last_task['modulation']=='16QAM'
    record=window.result_rows[0]
    folder=Path(record['folder'])
    source=folder/record['metadata']['baseband_filename']
    assert np.load(source).shape==(9000,)
    assert list(folder.glob('*.npy'))==[source] and source.name=='baseband_20k.npy'
    assert all(panel['source'].text()==str(source) for panel in window.exports.values())


def test_simulation_waveform_follows_every_modulation_in_settings(app,window):
    from usrp_studio.dsp import WaveformStream
    window.settle.setValue(0)
    window.duration.setValue(.04)
    combo=window.format_choice.single_combo
    for index in range(combo.count()):
        combo.setCurrentIndex(index)
        modulation=combo.currentData()
        window.simulation_button.click()
        assert window.current_title.text()==f'{modulation} 模拟采集'
        wait_for_simulation(app,window)
        assert not window.messages
        assert window.last_task['modulation']==modulation
        assert window.preview_source.text().startswith(modulation+' · ')
        assert window.result_table.item(index,1).text()==modulation
        record=window.result_rows[index]
        folder=Path(record['folder'])
        assert folder.is_relative_to(Path(window.output_dir.text())/'SIMULATION'/modulation)
        task=json.loads((folder/'receipt.json').read_bytes())['task']
        assert task['modulation']==modulation
        values=np.load(window.exports['npy']['source'].text())
        assert values.shape==(16000,)
        # Compare the saved IQ to the selected format after the simulated receiver's
        # startup samples and carrier offset. Noise and constant phase are allowed.
        reference=WaveformStream(task)
        reference.read(max(1024, task['filter_span']*task['sps']*10))
        expected=reference.read(len(values))*np.exp(2j*np.pi*3*np.arange(len(values))/task['rate'])
        similarity=abs(np.vdot(expected,values))/(np.linalg.norm(expected)*np.linalg.norm(values))
        assert similarity>.99, (modulation,similarity)
        window.open_result(index,0)
        assert window.last_task['modulation']==modulation


def test_simulation_waveform_and_export_match_uncommitted_settings(app,window,tmp_path):
    from usrp_studio.labview_compat import continuous_pn_waveform,root_raised_cosine_taps
    assert window.plan is None
    window.switch_page(window.settings_index)
    window.format_choice.single_combo.setCurrentText('16QAM')
    window.rate_input.single_spin.setValue(400)
    window.duration.setValue(.08)
    window.carrier.setValue(915.25)
    window.sps.setValue(8)
    window.alpha.setValue(.35)
    window.filter_span.setValue(6)
    window.pn_order.setValue(15)
    window.tx_peak.setValue(.32)
    window.settle.setValue(0)
    window.switch_page(window.dashboard_index)
    window.simulation_button.click()
    wait_for_simulation(app,window)
    assert not window.messages and window.plan is None
    record=window.result_rows[0]
    folder=Path(record['folder'])
    receipt=json.loads((folder/'receipt.json').read_bytes())
    task=receipt['task']
    assert task==window.last_task==record['task']
    assert task['sps']==8 and task['alpha']==.35 and task['filter_span']==6
    assert task['pn_order']==15 and task['tx_peak']==.32 and task['carrier']==915250000
    assert task['modulation']=='16QAM' and task['duration']==.08 and task['rate']==400000
    values=np.load(folder/receipt['metadata']['baseband_filename'],allow_pickle=False)
    assert values.shape==(32000,) and np.isfinite(values).all()
    assert values.real.std()>.01 and values.imag.std()>.01
    # Independent full-period reference, using explicit settings (not the receipt).
    period=continuous_pn_waveform('16QAM',400000,sps=8,span=6,alpha=.35,pn_order=15).y
    taps=root_raised_cosine_taps(8,6,.35)
    scale=.32/max(np.sum(abs(taps[i::8])) for i in range(8))
    expected=period[1024:1024+len(values)]*scale*.35*np.exp(1j*(.25+2*np.pi*3*np.arange(len(values))/400000))
    assert np.sqrt(np.mean(abs(values-expected)**2))<.0032
    window.open_result(0,0)
    assert window.last_task==task and window.signal_views.last_recovery.locked
    panel=window.exports['npy']
    panel['directory'].setText(str(tmp_path/'out'))
    panel['action'].click()
    deadline=time.monotonic()+5
    while window.busy and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert not window.busy and window.export_notice.windowTitle()=='导出成功'
    np.testing.assert_array_equal(np.load(tmp_path/'out'/'original_iq.npy',allow_pickle=False),values)


def test_simulation_repeats_imported_distances_with_current_settings(app,window):
    gains={'1.5':{'tx':7,'rx':2},'5':{'tx':12,'rx':5}}
    window._load_import(Plan(rates=[20000],modulations=['BPSK'],distances=[1.5,5],gains=gains,
                             sps=12,alpha=.4,filter_span=8,pn_order=14,carrier=910e6,
                             tx_peak=.45,duration=.1,repetitions=2,settle_seconds=.05))
    window.alpha.setValue(.25)
    window.apply_button.click()
    before=window.plan.tasks()
    start=time.monotonic()
    window.simulation_button.click()
    assert window.stat_values[0].text()=='4'
    wait_for_simulation(app,window)
    assert time.monotonic()-start >= 4*(.1+.05)
    assert not window.messages and window.plan.tasks()==before
    assert len(window.result_rows)==4
    assert len({r['folder'] for r in window.result_rows})==4
    for row,prior in zip(window.result_rows,before):
        task=row['task']
        for field in ('distance','gains','rate','carrier','sps','filter_span','pn_order','tx_peak',
                      'duration','repetition','settle_seconds'):
            assert task[field]==prior[field]
        assert task['alpha']==.25
        array=np.load(Path(row['folder'])/row['metadata']['baseband_filename'])
        assert array.shape==(2000,) and np.isfinite(array).all() and np.any(array)
    assert window.result_table.currentRow()==3 and '4 条' in window.preview_source.text()


def test_simulation_rejects_invalid_filter_and_stops_during_settling(app,window,tmp_path):
    window.filter_span.setValue(5)
    window.simulation_button.click()
    assert window.simulation is None and '偶数' in window.messages[-1]
    window.filter_span.setValue(6)
    window.settle.setValue(60)
    window.simulation_button.click()
    window.stop_button.click()
    wait_for_simulation(app,window,timeout=3)
    assert not window.result_rows and not list(tmp_path.rglob('*.npy'))


def check_simulation_queue(app,window,monkeypatch):
    def unexpected_prompt(*args):
        pytest.fail('执行任务表时不应另选调制或采样率')
    monkeypatch.setattr(QtWidgets.QInputDialog,'getItem',unexpected_prompt)
    tasks=window.plan.tasks()
    window.switch_page(window.dashboard_index)
    window.simulation_button.click()
    wait_for_simulation(app,window,timeout=20)
    assert not window.messages and window.plan.tasks()==tasks
    assert [r['task'] for r in window.result_rows]==tasks
    assert len({r['folder'] for r in window.result_rows})==len(tasks)
    assert window.progress_text.text()==f'{len(tasks)} / {len(tasks)}'
    assert window.total_progress.value()==1000
    for i,(task,row) in enumerate(zip(tasks,window.result_rows)):
        folder=Path(row['folder'])
        receipt=json.loads((folder/'receipt.json').read_bytes())
        assert receipt['task']==task
        data=np.load(folder/receipt['metadata']['baseband_filename'],allow_pickle=False)
        assert data.size==round(task['rate']*task['duration']) and np.isfinite(data).all() and np.any(data)
        assert window.task_table.item(i,6).text()=='模拟完成'
        assert window.task_table.item(i,7).text()=='100%'
    assert window.last_task==tasks[-1]


def test_simulation_combines_compatible_import_fields_only(app,window,monkeypatch,tmp_path):
    groups=[Plan(name=mod,rates=[400000],modulations=[mod],distances=[1],
                 gains={'1':{'tx':12,'rx':5}},duration=.05,repetitions=1,settle_seconds=0)
            for mod in ['QPSK','8PSK']]
    queue=gui.PlanQueue(groups)
    path=tmp_path/'self_1.json'
    path.write_text(json.dumps(queue.to_dict()))
    monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(path),'JSON'))
    window.switch_page(window.settings_index)
    window.scan_mode_button.click()
    window.import_button.click()
    assert window.format_choice.values()==['QPSK','8PSK'] and not hasattr(window,'group_picker')
    window.apply_button.click()
    assert window.plan.tasks()==queue.tasks()
    check_simulation_queue(app,window,monkeypatch)
    window.switch_page(window.settings_index)
    click_task_cell(app,window,0)
    assert window.format_choice.values()==['8PSK'] and window.task_table.rowCount()==1


def test_saved_and_exported_npy_preview_uses_exact_record(app,window,tmp_path):
    window._load_import(gui.PlanQueue([
        Plan(rates=[rate],modulations=[mod],distances=[1],duration=.1,repetitions=1,settle_seconds=0)
        for mod,rate in [('QPSK',400000),('8PSK',1000000)]]))
    window.simulation_button.click()
    wait_for_simulation(app,window)
    assert len(window.result_rows)==2
    panel=window.exports['npy']
    for i,row in enumerate(window.result_rows):
        def check(path):
            app.processEvents()
            assert window.pages.currentIndex()==window.dashboard_index
            assert window.task_table.currentRow()==i
            assert window.last_task==row['task'] and window.last_rate==row['task']['rate']
            views=window.signal_views
            assert all(plot.isVisible() for plot in views.plots)
            data=np.load(path,allow_pickle=False)[:32768]
            np.testing.assert_array_equal(window.last_data,data)
            detail=data[-8192:][:400]
            np.testing.assert_array_equal(views.i_curve.getData()[1],detail.real)
            np.testing.assert_array_equal(views.q_curve.getData()[1],detail.imag)
            assert views.last_recovery.locked and len(views.scatter.data)>1000
            x,y=views.scatter.getData()
            np.testing.assert_allclose(x+1j*y,views.last_recovery.symbols[-2048:])
            freq,power=views.spectrum.getData()
            assert freq[0]==-row['task']['rate']/2000
            h=np.hanning(4096)
            spectrum=np.fft.fftshift(np.fft.fft(data[-8192:][:4096]*h))/h.sum()
            np.testing.assert_allclose(power,20*np.log10(np.maximum(abs(spectrum),1e-7)),atol=1e-5)
        window.reset_signal_views()
        window.switch_page(window.data_index)
        window.result_table.cellDoubleClicked.emit(i,1)
        check(Path(row['folder'])/row['metadata']['baseband_filename'])
        window.switch_page(window.data_index)
        out=tmp_path/f'export{i}'
        panel['directory'].setText(str(out))
        panel['digits'].setCurrentIndex(panel['digits'].findData(5))
        panel['action'].click()
        deadline=time.monotonic()+5
        while window.busy and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.01)
        window.reset_signal_views()
        window.select_record(1-i,0)
        next(b for b in window.export_notice.findChildren(QtWidgets.QPushButton) if b.text()=='预览信号').click()
        check(next(out.glob('*.npy')))
    assert not window.messages


def test_simulation_runs_all_imported_conditions_except_removed_row(app,window,monkeypatch):
    window.switch_page(window.settings_index)
    window._load_import(Plan(rates=[20000,1000000],modulations=['8PSK','16QAM'],distances=[1,5],
                             duration=.05,repetitions=2,settle_seconds=0))
    click_task_cell(app,window,4)
    assert window.task_table.rowCount()==15
    check_simulation_queue(app,window,monkeypatch)


def test_simulation_runs_manual_duplicates_and_ignores_unqueued_draft(app,window,monkeypatch):
    window.duration.setValue(.06)
    window.settle.setValue(0)
    window.apply_button.click()
    window.apply_button.click()
    window.duration.setValue(.09)
    window.format_choice.single_combo.setCurrentText('16QAM')
    window.rate_input.single_spin.setValue(1000)
    window.alpha.setValue(.4)
    window.apply_button.click()
    window.format_choice.single_combo.setCurrentText('BPSK')
    window.duration.setValue(60)
    assert [t['modulation'] for t in window.plan.tasks()]==['QPSK','QPSK','16QAM']
    check_simulation_queue(app,window,monkeypatch)


def test_simulation_imported_selection_does_not_limit_queue(app,window,monkeypatch):
    window.switch_page(window.settings_index)
    queue=gui.PlanQueue([Plan(rates=[rate],modulations=[mod],distances=[1],
                              duration=.05,repetitions=1,settle_seconds=0)
                         for rate,mod in [(400000,'QPSK'),(20000,'BPSK'),(400000,'QPSK')]])
    window._load_import(queue)
    click_task_cell(app,window,1,1)
    assert window.format_choice.values()==['BPSK'] and window.rate_input.values()==[20000]
    assert window.plan.tasks()==queue.tasks()
    check_simulation_queue(app,window,monkeypatch)


def test_simulation_keeps_existing_plan_and_results_and_handles_stop(app,window,tmp_path,monkeypatch):
    window.duration.setValue(.2)
    window.format_choice.single_combo.setCurrentText('16QAM')
    window.apply_plan()
    tasks=window.plan.tasks()
    window.total_progress.setValue(275)
    window.task_table.item(0,6).setText('已保存')
    window.progress_text.setText('1 / 3')
    from usrp_studio.coordinator import SimulationRadio
    real_receive=SimulationRadio.receive
    def fast(self,*args):
        self.speed=100
        return real_receive(self,*args)
    monkeypatch.setattr(SimulationRadio,'receive',fast)
    for i in range(2):
        window.simulation_button.click()
        wait_for_simulation(app,window)
        assert len(window.result_rows)==i+1 and window.result_table.currentRow()==i
        assert window.result_table.item(i,0).text()==f'模拟 {i+1}'
    files=[Path(r['folder'])/r['metadata']['baseband_filename'] for r in window.result_rows]
    assert files[0]!=files[1] and not np.array_equal(np.load(files[0]),np.load(files[1]))
    monkeypatch.setattr(SimulationRadio,'receive',real_receive)
    window.simulation_button.click()
    window.stop_button.click()
    wait_for_simulation(app,window)
    assert window.preview_source.text()=='模拟采集已停止'
    assert window.plan.tasks()==tasks and window.start_button.isEnabled()
    assert window.total_progress.value()==275 and window.progress_text.text()=='1 / 3'
    assert window.task_table.item(0,6).text()=='已保存'
    assert window.result_table.rowCount()==2 and window.result_table.currentRow()==1
    assert not window.messages
    window.output_dir.setText(str(files[0]))
    window.simulation_button.click()
    wait_for_simulation(app,window)
    assert '模拟采集失败' in window.messages[-1] and len(window.result_rows)==2
    assert window.simulation_button.isEnabled() and window.monitor_button.isEnabled()
    window.output_dir.setText(str(tmp_path/'captures'))
    window.messages.clear()
    configure_small_plan(window)
    window.apply_plan()
    window.start_plan()
    try:
        assert not window.simulation_button.isEnabled()
        assert [Path(r['folder']) for r in window.result_rows]==[p.parent for p in files]
    finally:
        window.stop_plan()
        wait_for_plan(app,window)
    assert window.simulation_button.isEnabled() and not window.messages


def test_independent_monitor_streams_without_plan_files_and_blocks_plan(app,window,tmp_path):
    window.rate_input.single_spin.setValue(500)
    window.format_choice.single_combo.setCurrentIndex(window.format_choice.single_combo.findData('256QAM'))
    window.distance_editor.rows[0]['distance'].setValue(2.5)
    window.distance_editor.rows[0]['rx'].setValue(5)
    window.apply_plan()
    window.toggle_monitor()
    assert window.monitor.task['rate']==500000
    assert window.monitor.task['modulation']=='256QAM'
    assert window.monitor.task['distance']==2.5 and window.monitor.task['gains']['rx']==5
    monitor=window.monitor
    try:
        deadline=time.monotonic()+4
        while time.monotonic()<deadline and window.receive_frame_count<2:
            app.processEvents();time.sleep(.01)
        assert window.receive_frame_count>=2
        assert '仿真监听' in window.preview_source.text()
        assert not window.start_button.isEnabled() and not window.pages.widget(window.settings_index).isEnabled()
        assert not window.pages.widget(window.devices_index).isEnabled()
        assert window.monitor_button.isEnabled() and not window.simulation_button.isEnabled()
        assert window.monitor_button.toolTip()=='停止监听'
        window.start_plan()
        assert window.controller is None
        assert not list(tmp_path.rglob('*.npy')) and not list(tmp_path.rglob('receipt.json'))
    finally:
        window.toggle_monitor()
        deadline=time.monotonic()+4
        while time.monotonic()<deadline and window.monitor is not None:
            app.processEvents();time.sleep(.01)
    assert window.monitor is None and monitor.closed and not monitor.thread.is_alive()
    assert window.start_button.isEnabled() and window.monitor_button.toolTip()=='预览接收'
    assert '最后一帧已冻结' in window.preview_source.text()


def test_only_locked_symbols_display_and_loss_of_lock_clears_stale_points(app,window):
    from test_recovery import channel_fixture
    task,data,cfo=channel_fixture('QPSK',400000)
    window.signal_views.update_data(data,400000,task)
    assert window.signal_views.last_recovery.locked
    assert window.signal_views.constellation_title.text() == '星座图'
    assert not window.signal_views.plots[1].toolTip()
    recovered=window.signal_views.last_recovery
    np.testing.assert_array_equal(window.signal_views.scatter.data['x'],recovered.symbols[-2048:].real)
    np.testing.assert_array_equal(window.signal_views.scatter.data['y'],recovered.symbols[-2048:].imag)
    np.testing.assert_array_equal(window.signal_views.i_curve.getData()[1],data[-8192:][:400].real)
    window_fn=np.hanning(4096)
    fft=np.fft.fftshift(np.fft.fft(data[-8192:-4096]*window_fn))/window_fn.sum()
    np.testing.assert_allclose(window.signal_views.spectrum.getData()[1],20*np.log10(np.maximum(abs(fft),1e-7)))
    assert not window.signal_views.findChildren(QtWidgets.QComboBox)
    window.signal_views.update_data(np.zeros_like(data),400000,task)
    assert window.signal_views.constellation_title.text() == '星座图'
    assert not len(window.signal_views.scatter.data)
    assert not window.signal_views.plots[1].toolTip()
    assert window.signal_views.i_curve.getData()[1] is not None
    assert window.signal_views.spectrum.getData()[1] is not None


def test_user_gain_settings_persist_and_standard_plan_keeps_calibration(app,window):
    for controls in window.distance_editor.rows:controls['tx'].setValue(12);controls['rx'].setValue(5)
    window.save_profile()
    window.restore_standard()
    assert window.plan.gains['1']=={'tx':12,'rx':5}
    other=gui.MainWindow()
    try:
        assert all(r['tx'].value()==12 and r['rx'].value()==5 for r in other.distance_editor.rows)
    finally:other.close()


def test_single_pc_normal_start_sweeps_without_manual_worker(app,window):
    configure_small_plan(window,all_formats=True)
    assert window.topology.currentData()=='single_pc'
    window.tx_host.setText('unreachable.invalid')
    window.token.setText('')  # Local control generates its own private key.
    live_tx=[]
    servers=[]
    def observe(event):
        if event['kind']=='state' and event['state']=='distance':window.pause_resume()
        if event['kind']=='state' and event['state']=='capturing':
            server=window.local_run_server
            servers.append(server)
            live_tx.append(server.worker.status()['state'])
            assert server.httpd.server_address[0]=='127.0.0.1'
    window.bridge.event.connect(observe)
    window.start_plan()
    wait_for_plan(app,window)
    assert window.controller.state=='completed'
    assert window.completed_count==18
    assert live_tx==['transmitting']*18
    assert window.local_run_server is None
    assert all(not server.thread.is_alive() and server.worker._stop_confirmed() for server in servers)
    assert window.result_table.rowCount()==18 and not window.messages


def test_single_pc_stop_closes_both_roles(app,window):
    configure_small_plan(window,duration=2)
    services=[]
    def observe(event):
        if event['kind']=='state' and event['state']=='distance':window.pause_resume()
        if event['kind']=='state' and event['state']=='capturing':
            services.append(window.local_run_server)
            window.stop_plan()
    window.bridge.event.connect(observe)
    window.start_plan()
    wait_for_plan(app,window)
    assert window.controller.state=='stopped'
    assert window.completed_count==0
    assert services and services[0].worker._stop_confirmed()
    assert not services[0].thread.is_alive()
    assert window.local_run_server is None and not window.messages


def test_single_pc_rejects_same_hardware_device_before_start(app,window):
    window.backend.setCurrentIndex(window.backend.findData('ni'))
    window.rx_device.setText('192.168.10.2')
    window.tx_device.setText('192.168.10.2')
    window.apply_plan()
    window.start_plan()
    assert window.controller is None and window.local_run_server is None
    assert any('两个不同的设备地址' in message for message in window.messages)


def test_single_pc_failed_launch_cleans_up_service(app,window,monkeypatch):
    configure_small_plan(window)
    services=[]
    def fail(client,settings):
        services.append(window.local_run_server)
        raise RuntimeError('injected controller startup failure')
    monkeypatch.setattr(window,'_start_controller',fail)
    window.start_plan()
    assert window.local_run_server is None
    assert services and not services[0].thread.is_alive()
    assert services[0].worker._stop_confirmed()
    assert window.messages==['injected controller startup failure']


def test_two_pc_selection_preserves_manual_control_and_profile(app,window,tmp_path):
    window.topology.setCurrentIndex(window.topology.findData('two_pc'))
    assert window.tx_host.isEnabled() and window.worker_button.isEnabled()
    window.tx_host.setText('192.168.50.7')
    window.save_profile()
    window.topology.setCurrentIndex(window.topology.findData('single_pc'))
    window._load_profile()
    assert window.topology.currentData()=='two_pc'
    assert window.tx_host.text()=='192.168.50.7'
    assert window.profile_values()['topology']=='two_pc'
    assert not window.messages


def test_portable_profile_after_moving_folder(window,tmp_path,monkeypatch):
    import shutil
    window.output_dir.setText(str(tmp_path/'captures'))
    window.save_profile()
    profile=tmp_path/'connection_profile.json'
    saved=json.loads(profile.read_bytes())
    assert saved['output_dir']=='captures'
    other=tmp_path/'换一台电脑'/'USRP Studio'
    other.mkdir(parents=True)
    shutil.copyfile(profile,other/profile.name)
    monkeypatch.setattr(gui,'app_folder',lambda:other)
    monkeypatch.chdir(tmp_path.parent)
    window._load_profile()
    assert Path(window.profile_values()['output_dir'])==other/'captures'
    window.output_dir.setText(str(tmp_path/'outside'))
    window.save_profile()
    window._load_profile()
    assert Path(window.output_dir.text())==tmp_path/'outside'


def test_legacy_remote_profile_keeps_two_pc_workflow(app,window,tmp_path):
    (tmp_path/'connection_profile.json').write_text(json.dumps({'tx_host':'192.168.50.8'}),encoding='utf-8')
    window._load_profile()
    assert window.topology.currentData()=='two_pc'
    assert window.worker_button.isEnabled() and not window.messages




def test_local_simulation_reopen_after_restart_and_export(app,window,tmp_path,monkeypatch):
    from usrp_studio.segments import simulation_records
    from usrp_studio.data_tools import export_iq
    window._load_import(gui.PlanQueue([
        Plan(rates=[rate],modulations=[mod],distances=[1],duration=.06,repetitions=1,settle_seconds=0)
        for rate,mod in [(400000,'QPSK'),(1000000,'8PSK'),(400000,'QPSK')]]))
    window.simulation_button.click()
    wait_for_simulation(app,window)
    root=tmp_path/'captures'/'SIMULATION'
    for name,body in [('bad','{'),('interrupted','{"status":"failed"}')]:
        (root/name).mkdir()
        (root/name/'receipt.json').write_text(body)
    assert len(simulation_records(root))==3
    event=window.result_rows[1]
    original=Path(event['folder'])/event['metadata']['baseband_filename']
    exported=Path(export_iq(original,tmp_path/'exports','npy')['output'])
    second=gui.MainWindow()
    try:
        second.backend.setCurrentIndex(0)
        bar=second.segments
        bar.root=tmp_path/'missing'
        second.local_button.click()
        assert bar.split.findData('simulation')==-1 and bar.tx.isHidden()
        latest=Path(window.result_rows[-1]['folder'])/window.result_rows[-1]['metadata']['baseband_filename']
        monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(latest),''))
        bar.browse.click()
        assert bar.path==latest and bar.index.maximum()==23
        bar.index.setValue(23)
        np.testing.assert_array_equal(bar.constellation_window.samples,np.load(latest)[7*1024:23*1024])
        assert not bar.next.isEnabled()
        monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:('',''))
        bar.browse.click()
        assert bar.path==latest and bar.index.value()==23
        monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(exported),''))
        bar.browse.click()
        assert bar.path==exported and bar.index.maximum()==58 and bar.index.value()==1
        assert second.last_rate==1000000 and second.last_task['modulation']=='8PSK'
        assert second.signal_views.last_recovery.locked
        np.testing.assert_array_equal(second.last_data,np.load(exported)[:1024])
        errors=[]
        monkeypatch.setattr(QtWidgets.QMessageBox,'warning',lambda *args:errors.append(args[-1]))
        invalid=tmp_path/'other.npy'
        np.save(invalid,np.zeros(60000,dtype=np.complex64))
        monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(invalid),''))
        bar.browse.click()
        assert errors and bar.path==exported
        monkeypatch.setattr(QtWidgets.QFileDialog,'getOpenFileName',lambda *args:(str(original),''))
        bar.browse.click()
        assert bar.path==original and bar.mod.isHidden() and bar.tx.isHidden()
    finally:
        second.close()








def test_local_toggle_preserves_each_viewbox_width(app,window,tmp_path):
    z=np.exp(.012j*np.arange(1024))
    np.save(tmp_path/"blocks.npy",np.stack([z*.0007, z*.03]))
    record=dict(split="test",mod="BPSK",tx="T3",file="blocks.npy",count=2,
                repeat=9,stamp="2026-10-31_08-42-23")
    doc=dict(length=1024,rate=400000,kind="recovered",records=[record])
    (tmp_path/"manifest.json").write_text(json.dumps(doc))
    window.segments.root=tmp_path

    def widths():
        for _ in range(5):app.processEvents()
        sizes=[(p.parentWidget().size().toTuple(),p.getViewBox().size().toTuple())
               for p in window.signal_views.plots]
        assert sizes[0] == sizes[1] == sizes[2]
        return sizes

    for size in [(1480,959),(1080,700)]:
        window.resize(*size)
        before=widths()
        window.local_button.click()
        window.segments.index.setValue(1)
        assert widths()==before
        window.segments.next.click()
        assert widths()==before
        window.local_button.click()
        assert widths()==before


def test_inline_empty_library_and_plot_proportions(app,window,tmp_path,monkeypatch):
    window.segments.root = tmp_path
    monkeypatch.setattr(QtWidgets.QFileDialog,"getExistingDirectory",lambda *a:pytest.fail("unexpected folder dialog"))
    window.local_button.click()
    assert window.segments.isVisible() and not window.segments.export.isEnabled()
    window.local_button.click()
    assert not window.segments.isVisible()
    for width, height in [(1080,700),(1480,959),(1707,1019),(1707,1067)]:
        window.resize(width,height)
        for _ in range(5):app.processEvents()
        left,center,right=[p.getViewBox().size() for p in window.signal_views.plots]
        assert left == center == right
        assert window.signal_views.plots[1].getViewBox().state['aspectLocked'] == 1


def test_maximized_and_restored_plot_sizes(app,window):
    for show in (window.showMaximized, window.showNormal):
        show()
        for _ in range(5):app.processEvents()
        assert not window.isFullScreen()
        sizes=[p.getViewBox().size() for p in window.signal_views.plots]
        assert sizes[0] == sizes[1] == sizes[2]








def test_local_recovered_symbols_follow_segment_without_changing_iq(app,window,tmp_path):
    from test_recovery import channel_fixture
    task,data,_=channel_fixture("BPSK",400000)
    blocks=data.astype(np.complex64).reshape(-1,1024)
    np.save(tmp_path/"bpsk.npy",blocks)
    row=dict(split="test",mod="BPSK",tx="T3",file="bpsk.npy",count=len(blocks),
             repeat=9,stamp="2026-10-31_08-42-23")
    doc=dict(length=1024,rate=400000,kind="recovered",records=[row])
    (tmp_path/"manifest.json").write_text(json.dumps(doc))
    window.segments.root=tmp_path
    window.local_button.click()
    views=window.signal_views
    for index in (15,16,0,31):
        window.segments.index.setValue(index+1)
        np.testing.assert_array_equal(window.last_data,blocks[index])
        np.testing.assert_array_equal(views.i_curve.getData()[1],blocks[index].real)
        assert views.last_recovery is None and views.constellation_title.text()=="星座图"
        first=min(max(0,index-8),len(blocks)-16)
        expected=blocks[first:first+16].ravel()[::16]
        assert len(expected)==1024
        assert "个符号" not in views.plots[1].toolTip()
        np.testing.assert_array_equal(views.scatter.data['x'],expected.real)
        np.testing.assert_array_equal(views.scatter.data['y'],expected.imag)
        win=np.hanning(1024)
        power=abs(np.fft.fftshift(np.fft.fft(blocks[index]*win)))/win.sum()
        np.testing.assert_allclose(views.spectrum.getData()[1],20*np.log10(np.maximum(power,1e-7)))


















def test_export_controls_share_input_edges(app,window):
    window.switch_page(window.data_index)
    for size in ((1080,700),(1480,960),(1720,1040)):
        window.resize(*size)
        for _ in range(4):app.processEvents()
        for panel in window.exports.values():
            fields=[panel[k] for k in ('source','directory','precision','digits')]
            assert len({(w.mapTo(window,QtCore.QPoint()).x(),w.width()) for w in fields})==1


def test_export_panels_and_record_selection(app,window,tmp_path):
    window.switch_page(window.data_index)
    app.processEvents()
    page=window.pages.widget(window.data_index)
    titles=[l.text() for l in page.findChildren(QtWidgets.QLabel)]
    assert 'NPY 导出' in titles and 'CSV 导出' in titles
    assert not {'文件采样率','分段长度'} & set(titles)
    assert all(titles.count(t)==2 for t in ('源文件','导出地址','数据精度','小数位数'))
    src=tmp_path/'complex.npy'
    np.save(src,np.array([1.12345678-.8765432j,.25j]))
    event={'task':window.read_plan().tasks()[0],'folder':tmp_path,
           'metadata':{'baseband_filename':src.name,'baseband_samples':2,'mean_power_dbfs':-4,'simulated':True}}
    window._result_row(event)
    other={**event,'metadata':{**event['metadata'],'baseband_filename':'other.npy'}}
    window._result_row(other)
    from PySide6.QtTest import QTest
    table=window.result_table
    table.setCurrentCell(1,0)
    QTest.keyClick(table,QtCore.Qt.Key.Key_Up)
    assert all(panel['source'].text()==str(src) for panel in window.exports.values())
    for i,filename in [(1,'other.npy'),(0,src.name)]:
        QTest.mouseClick(table.viewport(),QtCore.Qt.MouseButton.LeftButton,
                         pos=table.visualItemRect(table.item(i,0)).center())
        assert all(panel['source'].text()==str(tmp_path/filename) for panel in window.exports.values())
    for kind,panel in window.exports.items():
        assert panel['source'].text()==str(src)
        panel['directory'].setText(str(tmp_path/kind))
        panel['precision'].setCurrentIndex(panel['precision'].findData(32))
        panel['digits'].setCurrentIndex(panel['digits'].findData(3))
        panel['action'].click()
        deadline=time.monotonic()+4
        while window.busy and time.monotonic()<deadline:
            app.processEvents();time.sleep(.01)
        assert not window.busy and '已导出 2 点' in window.data_status.text()
        notice=window.export_notice
        assert notice.isVisible() and notice.windowTitle()=='导出成功'
        assert str(tmp_path/kind/f'complex.{kind}') in notice.findChild(QtWidgets.QTextEdit).toPlainText()
        notice.accept()
        assert window.export_notice is None
    assert (tmp_path/'csv/complex.csv').read_text().splitlines()==['I,Q','1.123,-0.877','0.000,0.250']
    np.testing.assert_array_equal(np.load(tmp_path/'npy/complex.npy'),np.array([1.123-.877j,.25j],np.complex64))
    assert not window.messages


def test_export_notice_uses_actual_filename_and_reports_errors(app,window,tmp_path,monkeypatch):
    opened=[]
    monkeypatch.setattr(QtGui.QDesktopServices,'openUrl',lambda url:opened.append(Path(url.toLocalFile())) or True)
    src=tmp_path/'same.npy'
    np.save(src,np.array([1+1j],np.complex64))
    panel=window.exports['npy']
    panel['directory'].setText(str(tmp_path))
    def export(source):
        panel['source'].setText(source)
        panel['action'].click()
        deadline=time.monotonic()+4
        while window.busy and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.01)
        assert not window.busy and window.export_notice.isVisible()
        return window.export_notice
    dialog=export(str(src))
    out=tmp_path/'same_1.npy'
    assert dialog.windowTitle()=='导出成功' and out.is_file()
    assert str(out) in dialog.findChild(QtWidgets.QTextEdit).toPlainText()
    next(b for b in dialog.findChildren(QtWidgets.QPushButton) if b.text()=='打开文件夹').click()
    assert opened==[tmp_path] and window.export_notice is None
    for bad in ('',str(tmp_path/'missing.npy')):
        dialog=export(bad)
        assert dialog.windowTitle()=='导出失败' and '导出失败' in window.data_status.text()
        assert all(b.text()!='打开文件夹' for b in dialog.findChildren(QtWidgets.QPushButton))


def test_discovery_is_not_service_health_and_plan_refresh_keeps_status(app,window,monkeypatch):
    found=[]
    monkeypatch.setattr(gui,'discover_devices',lambda _:found)
    window.backend.setCurrentIndex(window.backend.findData('ni'))
    assert window.header_state.text()=='未检测'
    def check(expected):
        window.check_connection()
        deadline=time.monotonic()+3
        while window._probe_pending and time.monotonic()<deadline:
            app.processEvents();time.sleep(.01)
        assert not window._probe_pending
        assert window.header_state.text()==expected
        window.refresh_plan()
        assert window.header_state.text()==expected
        assert window.local_run_server is None
    check('未连接')
    found.append({'address':'192.168.88.88'})
    check('未连接')
    found.append({'address':window.rx_device.text()})
    check('仅接收连接')
    found.append({'address':window.tx_device.text()})
    check('已连接')
    del found[1]
    check('仅发射连接')
    window.rx_device.setText(window.tx_device.text())
    check('配置错误')
    def fail(path):raise RuntimeError('driver error')
    monkeypatch.setattr(gui,'discover_devices',fail)
    check('检测失败')
    assert 'driver error' in window.connection_status.text()


def test_probe_from_previous_settings_cannot_overwrite_new_status(app,window):
    window.backend.setCurrentIndex(window.backend.findData('ni'))
    revision=window._probe_revision
    window.rx_device.setText('192.168.11.12')
    result=dict(job='devices',revision=revision,value=('已连接','旧地址',[]))
    window.handle_job(result)
    assert window.header_state.text()=='未检测'
    window.backend.setCurrentIndex(window.backend.findData('simulation'))
    window.handle_job(result)
    assert window.header_state.text()=='仿真'


def test_centered_fields_and_tables_and_compact_y_axis(app,window):
    center=QtCore.Qt.AlignmentFlag.AlignCenter
    window.apply_button.click()
    assert window.format_choice.single_combo.currentText()=='QPSK'
    for field in [window.rate_input.single_spin,*window._numbers,window.distance_editor.rows[0]['distance'],
                  window.rx_device,window.output_dir,window.exports['csv']['directory']]:
        assert field.alignment() & center==center
    for c in range(window.task_table.columnCount()):
        assert window.task_table.item(0,c).textAlignment()==center.value
    views=window.signal_views
    views.update_data(np.exp(.1j*np.arange(1024))*.66,400000,{'modulation':None})
    for _ in range(5):app.processEvents()
    window.grab()
    left=views.plots[0].getAxis('left')
    assert left.label.x()>0
    assert len({p.getViewBox().width() for p in views.plots})==1


def test_device_actions_align_and_feedback_stays_dismissed(app,window,monkeypatch):
    window.switch_page(window.devices_index)
    page=window.pages.widget(window.devices_index).widget()
    assert not hasattr(window,'driver_status')
    left,right=window.discovery_feedback,window.connection_feedback
    assert not left.isVisible() and not right.isVisible()
    def aligned():
        for _ in range(4):app.processEvents()
        buttons=[window.find_button,window.ip_button,window.check_button]
        assert len({b.mapTo(page,b.rect().topLeft()).y() for b in buttons})==1
        assert len({b.height() for b in buttons})==1
    for mode in ('two_pc','single_pc'):
        window.topology.setCurrentIndex(window.topology.findData(mode))
        aligned()
    found=[]
    monkeypatch.setattr(gui,'discover_devices',lambda _:found)
    window.backend.setCurrentIndex(window.backend.findData('ni'))
    def settle():
        deadline=time.monotonic()+4
        while window._probe_pending and time.monotonic()<deadline:
            app.processEvents();time.sleep(.01)
        assert not window._probe_pending
        aligned()
    window._probe_devices()
    settle()
    assert not left.isVisible() and not right.isVisible()
    window.find_button.click()
    settle()
    assert left.isVisible() and not right.isVisible()
    assert left.mark.accessibleName()=='失败' and '未发现' in left.message.text()
    window.check_button.click()
    settle()
    assert right.isVisible() and right.mark.accessibleName()=='失败'
    left.dismiss.click()
    assert not left.isVisible() and right.isVisible()
    found.extend([{'address':window.tx_device.text()},{'address':window.rx_device.text()}])
    window._probe_devices()
    settle()
    assert not left.isVisible() and right.mark.accessibleName()=='成功'
    assert window.header_state.text()=='已连接'
    right.dismiss.click()
    window.find_button.click()
    settle()
    assert not right.isVisible() and left.mark.accessibleName()=='成功'
    assert window.rx_device.text() in left.message.text()
    left.dismiss.click()
    window._probe_devices()
    settle()
    assert not left.isVisible() and not right.isVisible()


def test_local_ip_result_respects_closing_and_latest_query(app,window,monkeypatch):
    window.switch_page(window.devices_index)
    left=window.discovery_feedback
    jobs=[]
    monkeypatch.setattr(window,'background',lambda kind,fn,**ctx:jobs.append(dict(job=kind,**ctx)))
    window.ip_button.click()
    assert left.isVisible() and not left.mark.isVisible()
    left.dismiss.click()
    window.handle_job(dict(jobs[0],value=['192.168.0.1']))
    assert not left.isVisible()
    window.ip_button.click()
    window.handle_job(dict(jobs[1],error='查询失败'))
    assert left.message.text()=='查询失败' and left.mark.accessibleName()=='失败'
    window.ip_button.click()
    window.handle_job(dict(jobs[2],value=['192.168.1.2']))
    window.handle_job(dict(jobs[1],value=['192.168.0.1']))
    assert left.message.text()=='192.168.1.2' and left.mark.accessibleName()=='成功'
    window.find_button.click()
    window.handle_job(dict(jobs[2],value=['192.168.2.3']))
    assert '192.168.2.3' not in left.message.text()






def test_capture_only(app,window):
    assert window.pages.count()==4
    assert [nav.accessibleName() for nav in window.navigation]==['设置','设备','采集','数据']
    assert not hasattr(window,'inference_page')
    assert not gui.asset('models').exists()
