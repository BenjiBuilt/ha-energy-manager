#!/bin/sh
# Read the log level chosen on the app's Configuration tab, then start.
if [ -f /data/options.json ]; then
  LOG_LEVEL=$(python3 -c "import json;print(json.load(open('/data/options.json')).get('log_level','info'))")
  export LOG_LEVEL
fi
cd /opt/energy_manager
exec python3 -m app.main
