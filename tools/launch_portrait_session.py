"""Restart the studio with a session key via a private stdin pipe, never a file."""
import getpass
import json
from pathlib import Path
import subprocess
import argparse

root=Path(__file__).resolve().parent.parent
parser=argparse.ArgumentParser();parser.add_argument('--group',action='store_true');args=parser.parse_args()
key=getpass.getpass('Gemini session key (hidden): ')
with (root/'app-output.log').open('a',encoding='utf-8') as out, (root/'app-errors.log').open('a',encoding='utf-8') as err:
    child=subprocess.Popen([str(root/'.venv/Scripts/python.exe'),'-m','launchers.portrait_app','--session-stdin'],
        cwd=root,stdin=subprocess.PIPE,stdout=out,stderr=err,text=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    child.stdin.write(json.dumps({'provider':'Gemini','api_key':key,'subject_mode':'Group portrait (up to 4)' if args.group else 'Single visitor','drawing_style':'Line art'})+'\n')
    child.stdin.close()
key=None
print('Portrait Studio launched; process',child.pid)
