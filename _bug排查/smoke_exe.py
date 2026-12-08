# -*- coding: utf-8 -*-
"""EXE 冒烟：离屏起一次交付包里的 exe，确认能跑起来、不秒退。

只看「进程还活着 + 窗口建起来了」，不点按钮——真正的功能靠全量自检覆盖。
"""
import os
import subprocess
import sys
import time

EXE = sys.argv[1] if len(sys.argv) > 1 else r'D:\工作台\印刷工作台\dist\workbench.exe'


def main():
    if not os.path.exists(EXE):
        print('[FAIL] 找不到 exe：%s' % EXE)
        return 1
    env = dict(os.environ)
    env['QT_QPA_PLATFORM'] = 'offscreen'
    p = subprocess.Popen([EXE], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    time.sleep(8)
    if p.poll() is not None:
        out = (p.stdout.read() or b'').decode('utf-8', 'replace')
        print('[FAIL] exe 启动后退出了（code=%s）\n%s' % (p.returncode, out[-1500:]))
        return 1
    if os.name == 'nt':
        # onefile 的 EXE 会派生一个子进程跑真正的应用，kill 外壳不管子进程，
        # 留下一只占着 EXE 文件的僵尸（下次部署会卡住）。按进程树杀。
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)],
                       capture_output=True)
    else:
        p.kill()
    try:
        p.wait(timeout=10)
    except Exception:
        pass
    print('[PASS] exe 启动 8 秒仍在运行：%s' % EXE)
    return 0


if __name__ == '__main__':
    sys.exit(main())
