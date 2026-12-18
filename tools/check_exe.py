"""Opens the built program for about 10 seconds, then closes it: start time, memory, exit code, nothing left over."""
import os,tempfile; os.environ['SYSSENTINEL_NAME']='SysSentinelCheck'; DATA=os.environ['SYSSENTINEL_DATA']=tempfile.mkdtemp()      # never the settings of the owner
import subprocess,time,ctypes,psutil,pathlib,sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent)); from monitor import single_win as single
from ctypes import wintypes as W
u=ctypes.windll.user32; t=time.perf_counter(); p=subprocess.Popen([str(pathlib.Path(__file__).resolve().parent.parent/'dist'/'SysSentinel.exe')])
def tree(): 
    try: a=psutil.Process(p.pid); return [a,*a.children(recursive=True)]
    except psutil.Error: return []
def wins():
    pids={x.pid for x in tree()}; out=[]
    @ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    def cb(h,_):
        i=W.DWORD(); u.GetWindowThreadProcessId(h,ctypes.byref(i))
        if i.value in pids and u.IsWindowVisible(h):
            b=ctypes.create_unicode_buffer(99); u.GetWindowTextW(h,b,99); out.append((h,b.value))
        return True
    u.EnumWindows(cb,0); return out
try:
    while not wins() and time.perf_counter()-t<15: time.sleep(.02)
    print('window after %.2f s'%(time.perf_counter()-t)); time.sleep(8)
    mine=[x for x in tree() if 'SysSentinel' in x.name()]; ws=wins()
    print('private MB',[round(x.memory_info().private/1e6) for x in mine],'windows',[n for _,n in ws])
    print('asked to end:',single._signal(single.NAME+'.quit'))     # closing the window is not enough while the desktop panel is on
    print('exit code',p.wait(15),'left over',len(tree()))
finally:
    for x in tree(): x.kill()

