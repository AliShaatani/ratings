#!/bin/bash
# Runs on every codespace start. setsid keeps the processes alive after this script exits.
cd /home/frappe/frappe-bench
mkdir -p logs
setsid nohup bench --site demo.localhost serve --port 8000 > logs/web.log 2>&1 &
setsid nohup bench worker > logs/worker.log 2>&1 &
setsid nohup bench schedule > logs/schedule.log 2>&1 &
