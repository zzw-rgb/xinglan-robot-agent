"""Run on gpu-server in the existing QwenDive gateway environment, once per request."""
import asyncio, json, sys
sys.path.insert(0, 'QwenDive')
from server import gateway

async def plan():
    data = json.load(sys.stdin)
    try:
        step, latency, _ = await gateway._plan_skydive_windows_batch(
            data['jpeg'], '千跃，点击「' + data['intent'] + '」按钮。只给出一次 click，使用控件中心坐标。',
            [], data['window'], addressee_ctx={'force_addressed': True})
        print(json.dumps({'step': step, 'ms': round(latency)}))
    finally:
        await gateway.on_shutdown()

if __name__ == '__main__':
    asyncio.run(plan())
