"""Robot-only launcher; business API and MySQL run on the PC."""
import argparse
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request
import json
ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser(description='机械臂客户端启动，不连接数据库')
    parser.add_argument('--pc-ip')
    parser.add_argument('--check-only',action='store_true')
    args=parser.parse_args()
    peer=os.environ.get('SSH_CONNECTION') or os.environ.get('SSH_CLIENT','')
    configured = os.environ.get('ROBOT_BRIDGE_URL', '')
    pc=args.pc_ip or (peer.split()[0] if peer.split() else urllib.parse.urlsplit(configured).hostname or '')
    if not pc:
        parser.error('未检测到 SSH 来源，请用 --pc-ip 指定电脑地址。')
    if args.check_only:
        url='http://%s:5000/api/web/context' % pc
        print('[检查地址] %s（局域网直连，不使用 HTTP 代理）' % url,flush=True)
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(url,timeout=3) as response:
                context=json.load(response)
        except urllib.error.HTTPError as error:
            detail=error.read(2048).decode('utf-8',errors='replace')
            raise RuntimeError('电脑返回 HTTP %s：%s；请确认电脑使用 python app.py --with-backend --video 启动，而非仅页面转发模式。' % (error.code,detail)) from error
        if not context.get('auth_required'):
            raise RuntimeError('电脑业务 API 未启用登录权限，请检查配置。')
        print('电脑 API 可达；未连接数据库、未启动摄像头、未移动机械臂。')
        return
    os.execvp('bash',['bash',str(ROOT/'start_authenticated_robot.sh'),pc])

if __name__=='__main__':
    try: main()
    except (OSError,ValueError,RuntimeError) as error:
        print('[启动失败] %s' % error,file=sys.stderr)
        sys.exit(1)
