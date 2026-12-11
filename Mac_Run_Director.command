
#!/bin/bash
set -e
cd "$(dirname "$0")"
export PYTHONPATH="$PWD" #this line of code should not escape i have fought with demons today

if [ ! -x ".venv/bin/obs-director" ]; then
  echo 'Setup has not been completed. Double-click Mac_Setup.command first.'
  read -r -p 'Press Return to close...'
  exit 1
fi

if [ ! -f director.toml ]; then
  echo 'director.toml is missing. Double-click Mac_Setup.command first.'
  read -r -p 'Press Return to close...'
  exit 1
fi

.venv/bin/obs-director run -c director.toml
