import time
import store


def replay(uid):
    tests=[]
    def stage(name,detail,**fields):
        store.update(uid,name,'示例回放 · '+detail,**fields)
        time.sleep(0.45)
    stage('SNAPSHOT','内置 tinycalc 样例，未联网、未运行 Docker',commit='demo-v1')
    stage('INDEXING','定位 tinycalc.py 中的 floor_div')
    tests.append(dict(name='复现（示例）',exit_code=1,log='assert floor_div(-3, 2) == -2\nAssertionError: -1 != -2'))
    stage('REPRODUCING','负数除法向零截断',tests=tests,a2a={'mode':'模拟回放','skill':'reproduce-issue','state':'completed'})
    patch='--- a/tinycalc.py\n+++ b/tinycalc.py\n@@ -1,2 +1,2 @@\n def floor_div(a, b):\n-    return int(a / b)\n+    return a // b\n'
    stage('PATCHING','改用向下取整的整除运算',patch=patch,attempts=1)
    stage('VERIFYING','展示修复后预期结果')
    tests.extend([dict(name='F2P（示例）',exit_code=0,log='1 passed (simulated)'),dict(name='P2P（示例）',exit_code=0,log='3 passed (simulated)')])
    stage('SUCCEEDED','回放结束，不计入真实评测',tests=tests,report='仅为内置示例回放，未执行代码或调用模型。\nint(-1.5) 向零截断得到 -1，而 -3 // 2 向下取整得到 -2。')
