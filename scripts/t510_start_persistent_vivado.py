#!/usr/bin/env python3
"""Launch the desktop Vivado GUI under the user manager, then use MCP attach.

This does not open a project or submit any build. No automatic crash restart:
failed sessions/logs remain available for inspection.
"""
import argparse,json,os,pathlib,subprocess,time
from vivado_mcp.config import find_vivado
from vivado_mcp.vivado.gui_session import _locate_server_script,probe_vmcp_server

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port',type=int,default=9999);p.add_argument('--vivado');a=p.parse_args()
 if not 1024<=a.port<=65535:p.error('port must be 1024..65535')
 unit='t510-vivado-gui.service'
 if probe_vmcp_server('127.0.0.1',a.port):
  print(json.dumps({'state':'existing_GUI','port':a.port,'action':'attach only; no duplicate launch'}));return
 active=subprocess.check_output(['systemctl','--user','show',unit,'--property=ActiveState','--value'],text=True).strip()
 if active not in ('inactive','failed'):raise RuntimeError('GUI service already exists; inspect it instead of launching another')
 raw=subprocess.check_output(['systemctl','--user','show-environment'],text=True)
 desktop=dict(line.split('=',1) for line in raw.splitlines() if '=' in line)
 if not desktop.get('DISPLAY'):raise RuntimeError('desktop DISPLAY unavailable; cannot launch a persistent visible GUI')
 state=pathlib.Path.home()/'.local/state/t510-vivado';state.mkdir(parents=True,exist_ok=True)
 # Vivado's own rdiArgs.sh unconditionally selects en_US.UTF-8. Keep the
 # required locale private to this application instead of editing the vendor
 # installation or the host-wide locale configuration.
 locale_base=state/'locales';locale_dir=locale_base/'en_US.UTF-8'
 if not (locale_dir/'LC_IDENTIFICATION').exists():
  locale_base.mkdir(exist_ok=True)
  subprocess.run(['localedef','--no-archive','-i','en_US','-f','UTF-8',str(locale_dir)],check=True,capture_output=True,text=True)
 launch=state/time.strftime('%Y%m%dT%H%M%SZ',time.gmtime());launch.mkdir()
 server=_locate_server_script().resolve();bootstrap=launch/'attach-server.tcl'
 # Paths are generated locally; brace quoting prevents Tcl substitution.
 if any(c in str(server) for c in '{}\n\r'):raise RuntimeError('unsupported Tcl server path')
 bootstrap.write_text(f'set ::VMCP_PORT_PREF {a.port}\nsource {{{server}}}\n')
 env_args=['--setenv','LOCPATH='+str(locale_base),'--setenv','LANG=en_US.UTF-8','--setenv','LC_ALL=en_US.UTF-8']
 for key in ('DISPLAY','XAUTHORITY','XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS'):
  if desktop.get(key):env_args.extend(['--setenv',key+'='+desktop[key]])
 vivado=pathlib.Path(find_vivado(a.vivado)).resolve()
 # New hosts no longer ship libtinfo.so.5. Vivado includes its compatible
 # library, but a systemd service does not inherit the MCP server's path.
 compatibility=vivado.parent.parent/'lib/lnx64.o/SuSE'
 if (compatibility/'libtinfo.so.5').exists():
  env_args.extend(['--setenv','LD_LIBRARY_PATH='+str(compatibility)])
 command=['systemd-run','--user','--unit='+unit,'--description=Persistent T510 Vivado GUI (MCP attach only)',
  '--property=Type=exec','--property=Restart=no','--property=KillMode=control-group',
  '--property=StandardInput=null','--property=StandardOutput=journal','--property=StandardError=journal',
  '--working-directory='+str(launch),*env_args,str(vivado),'-mode','gui',
  '-source',str(bootstrap),'-log',str(launch/'vivado.log'),'-journal',str(launch/'vivado.jou')]
 if active=='failed':
  subprocess.run(['systemctl','--user','reset-failed',unit],check=True,capture_output=True,text=True)
 subprocess.run(command,check=True,capture_output=True,text=True)
 result={'state':'GUI_service_started','unit':unit,'port':a.port,'logs':str(launch),
  'mcp_mode':'attach','build_submitted':False,'automatic_restart':False}
 (state/'current.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
if __name__=='__main__':main()
