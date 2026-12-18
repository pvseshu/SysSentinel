"""The whole app end to end, off-screen, in about a minute: venv\\Scripts\\python tools\\check_flow.py
Add the word robot to do it all in the robot style.

It starts one busy Python program of its own and stops it through the app, like a user would. That program ends by itself
after 70 s, and a watchdog ends this script after 110 s. Settings, logs and pictures go to a temporary folder.
"""
import os, sys, tempfile, subprocess, time, threading
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); OUT=os.path.join(tempfile.gettempdir(),'syssentinel_check'); os.makedirs(OUT,exist_ok=True); sys.path.insert(0,ROOT); sys.dont_write_bytecode=True
threading.Thread(target=lambda:(time.sleep(110),print('WATCHDOG',flush=True),os._exit(3)),daemon=True).start()
import psutil
from monitor import busy, actions; busy.BusyTracker.MINUTES=0.1
from monitor.config import Settings
import pathlib; actions.folder=lambda n:(pathlib.Path(OUT)/n).mkdir(exist_ok=True) or pathlib.Path(OUT)/n
from monitor import startup; startup.enable=lambda on: print('FAIL the check touched the start entry')
from PySide6.QtCore import QTimer,QEventLoop,Qt,QPointF,QPoint,qInstallMessageHandler
from PySide6.QtGui import QPixmap,QColor,QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication
from ui import theme, dialogs; from ui.main_window import MainWindow
qInstallMessageHandler(lambda t,c,m: print('QT:',m))
# Other programs on this computer can be busy too. Whatever the list shows, only our own program may ever be stopped here.
def own():                              # the launcher of the virtual environment and the Python it starts
    try: return {child.pid,*(c.pid for c in psutil.Process(child.pid).children())}
    except psutil.Error: return {child.pid}
def limited(item,action):
    if item.kind=='win' and {p.pid for p in actions.members(item)}<=own(): return real(item,action)
    print('refused to',action,item.name,flush=True); return False,'refused by the check'
real=actions.perform; actions.perform=limited
child=subprocess.Popen([sys.executable,'-c','import time\nt=time.time()\nwhile time.time()-t<70: pass'],creationflags=0x08000000)
app=QApplication([]); app.setStyle('Fusion'); app.setFont(theme.ui(13)); app.setStyleSheet(theme.QSS); app.setQuitOnLastWindowClosed(False)
sp=os.path.join(OUT,'set2.json'); os.path.exists(sp) and os.remove(sp)
ROBOT='robot' in sys.argv; first=Settings(sp); first['robot_style']=ROBOT; w=MainWindow(first); w.settings['alerts']=False; w.resize(1240,800); w.move(9000,50); w.show()
import ui.system_page as S; S.DesktopPanel._place=lambda self: self.move(9100,100)
def wait(s): l=QEventLoop(); QTimer.singleShot(int(s*1000),l.quit); l.exec()
def ok(n,c): print('PASS' if c else 'FAIL',n,flush=True)
def g(x,n): x.grab().save(os.path.join(OUT,f'n_{n}.png'))
real,keep=(lambda *a:(True,'')),real      # prove the limit first, with an action that does nothing
from monitor.model import Item
ok('only its own program can be stopped', [limited(Item('x','win','other, as it should',pid=i),'stop')[0] for i in (os.getpid(),child.pid)]==[False,True]); real=keep
try:
    ok('style: '+('robot' if ROBOT else 'glass'), theme.ROBOT==ROBOT==w.face.isVisible())
    ok('panel is off by default', not w.panel and not w.settings['desktop_panel'])
    wait(14); ok('no system readings while the screen is hidden', w.sys_poller is None)
    att=w.pages['over'].attention; g(w,'min_over')
    mine=own(); n=next((i for i,r in enumerate(att.rows) if r[0]=='busy' and r[3].pid in mine),None)
    if n is None: print('FAIL our busy program is not in the list',[(r[0],r[3].name) for r in att.rows]); child.kill(); os._exit(1)
    pid=att.rows[n][3].pid
    ok('busy one is flagged, before all other kinds', all(r[0]=='busy' for r in att.rows[:n]))
    seen={}
    def look():
        seen['stop']=w.detail.view.buttons['stop'].isEnabled(); seen['facts']=dict(w.detail.view.facts.rows); w.detail.view.buttons['stop'].click()
    def confirm():
        d=app.activeModalWidget(); seen['confirm']=d.windowTitle(); g(d,'confirm'); d.yes.click()
    QTimer.singleShot(1500,look); QTimer.singleShot(2600,confirm)
    QTest.mouseClick(att,Qt.MouseButton.LeftButton,pos=QPoint(60,n*att.ROW+20)); wait(3)
    ok('details, then stop, then asked first: '+seen.get('confirm','?'), seen.get('stop') and 'Started by' in seen['facts'] and not psutil.pid_exists(pid))
    ok('its window is closed', w.detail is None)
    wait(3); ok('and it left the list', not any(r[3].pid==pid for r in att.rows))
    w.go('system'); wait(5); g(w,'min_system'); t=w.sys_poller; ok('readings start on the System screen', t and not t.idle and w.live.sys)
    names=lambda: sorted(b.text() for b in w.findChildren(QAbstractButton) if b.isVisible())
    for pg in w.pages:
        w.go(pg); wait(.2); a=names(); w.style_button.click(); wait(.2); b=names(); w.style_button.click()
        ok(f'{pg}: the same {len(a)} buttons in both styles', len(a)==len(b) and set(a)^set(b)=={'Glass style','Robot style'})
    ok('the style is remembered', Settings(sp)['robot_style']==ROBOT==theme.ROBOT)
    w.go('system'); wait(1); w.go('over'); a=len(w.live.trails['cpu_temp']); wait(4.5); ok('and stop when it is left', t.idle and len(w.live.trails['cpu_temp'])<=a+1)
    d=dialogs.SettingsDialog(w,w.settings); d.adjustSize(); d.show(); wait(.3); g(d,'settings'); d.fields['desktop_panel'].setChecked(True); d.apply(); d.close()
    w.set_panel(w.settings['desktop_panel']); wait(4)
    ok('panel after ticking it in Settings', w.panel.isVisible() and not t.idle and w.pages['system'].pin.isChecked())
    ok('it sits behind other windows', bool(w.panel.windowFlags()&Qt.WindowType.WindowStaysOnBottomHint))
    pm=QPixmap(w.panel.size()); pm.fill(QColor('#2a0710')); w.panel.render(pm,QPoint(),renderFlags=w.panel.RenderFlag.DrawChildren); pm.save(os.path.join(OUT,'n_panel.png'))
    w.close(); wait(.5); ok('closing the window keeps the panel', w.panel.isVisible() and not w.isVisible() and len(w.pollers)==5)
    w.set_panel(False); wait(.5); ok('closing the panel brings the app back', w.isVisible() and w.panel is None and t.idle and not Settings(sp)['desktop_panel'])
    w.close(); wait(.3); ok('then closing ends everything', not w.pollers)
finally:
    for p in psutil.Process().children(recursive=True):
        if 'while time.time' in ' '.join(p.cmdline()): p.kill()
    child.poll() is None and child.kill()
    print('pictures in',OUT,flush=True)
os._exit(0)
