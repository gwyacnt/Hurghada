#!/bin/bash
# The official installer writes the engine profile. This command never starts the model.
set -euo pipefail
umask 077
feed=${STRATA_FEED:-https://github.com/Niko1221/Strata/releases/download/v0.2.32}
case "$feed" in file://*) feed=${feed#file://} ;; esac
if [[ -d "$feed" ]]; then feed=$(cd -- "$feed" && pwd -P); fi
case "$feed" in https://*|/*) ;; *) echo "Use a signed HTTPS feed or local release directory." >&2; exit 2 ;; esac
cd -- "$(dirname -- "$0")/.."
mkdir -p models config logs runtime
[[ -s ../data/engine.key ]] || { echo "Set up the application API key before preparing the engine." >&2;exit 1; }

export STRATA_DL_CONNECTIONS=8 STRATA_SOURCE=huggingface
case "${1:-}" in
  gyro) family=gyro; variant=Gyro-S; more=();;
  qwen4) family=qwen4-35b-a3b; variant=UD-IQ3_XXS; more=(--effort off);;
  *) echo "Usage: $0 gyro|qwen4" >&2; exit 2 ;;
esac
id=$1
exec 8>runtime/prepare.lock
flock -n 8 || { echo "Another model is being prepared." >&2; exit 1; }
./bin/strata launch --plan --family "$family" --model "$variant" --context 16384 --vision cpu --mtp off \
    --data-dir "$PWD/models" --parallel 1 --port 18766 --feed "$feed" "${more[@]}" --output json > "logs/$id-plan.json"
python3 - "logs/$id-plan.json" <<'PYPLAN'
import json,sys
data=json.load(open(sys.argv[1]))
if not data.get('ok'):raise SystemExit(data.get('error','Strata planner failed.'))
plan=data['plan']
print(plan['download']['text'],flush=True)
for warning in plan.get('warnings',[]):print(warning,flush=True)
PYPLAN
if [[ ${STRATA_PLAN_ONLY:-0} = 1 ]]; then exit 0; fi
./bin/strata install -- --yes --no-start --no-browser --family "$family" --model "$variant" \
    --context 16384 --vision cpu --mtp off --data-dir "$PWD/models" --parallel 1 --feed "$feed" \
    --backend hip --gpu "${STRATA_TRIAL_GPU:-0}" --host 127.0.0.1 --port 18766 --source huggingface "${more[@]}"
python3 - "$id" "${family}-${variant,,}" <<'PY'
from pathlib import Path
import json,sys,subprocess
id,tag=sys.argv[1:]
src=Path('share/strata/install') / f'strata-{tag}.json'
config=json.loads(src.read_text())
assert config.get('backend')=='hip', 'The selected backend must be AMD HIP'
assert config.get('model_name') and config['args'], 'Incomplete generated configuration'
assert not config.get('mcp_servers') and not config.get('before_load')
config.pop('api_key',None)
if id=='gyro':
    config.setdefault('env',{})['STRATA_RESIDENT_HEADROOM_GIB']='6'
    if '--vram-reserve-mib' not in config['args']:
        config['args'].extend(['--vram-reserve-mib','3072'])
if id=='qwen4':
    # On a 32 GiB desktop keep the shared lookup table on the SSD.
    config['memory_guard']=True
    config.setdefault('env',{})['STRATA_RAM_KEEP_GIB']='6'
    args=config['args']
    if '--vram-reserve-mib' in args:
        args[args.index('--vram-reserve-mib')+1]='3072'
    else:
        args.extend(['--vram-reserve-mib','3072'])
    if '--ple-io' not in args:
        args.extend(['--ple-io','direct'])
config.update(host='127.0.0.1',port=18766,open_browser=False,offline=True,api_monitor=False,idle_unload_s=900)
def store(where,data):
    name=Path(where); temp=name.with_suffix('.tmp')
    temp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
    temp.replace(name)
store(f'config/{id}-run.json',config)
status=json.loads(subprocess.check_output(['./strata-start.sh',id,'--plan']))
assert status['ok'], 'No valid foreground service plan'
model={'gyro':'Qwen3.8 Flash Next · Gyro-S · Strata HIP','qwen4':'Qwen4 35B A3B · IQ3_XXS · Strata HIP'}[id]
store(f'{id}.json',{'name':model,'model':config['model_name'],'context':16384,'vision':bool(config.get('vision')),'tools':True,'extra_body':{'chat_template_kwargs':{'enable_thinking':False}}})
print("Prepared",model,config['model_name'],"pictures:",bool(config.get('vision')))
PY
