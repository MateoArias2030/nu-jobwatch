@echo off
rem Runs NU Job Watch from this folder and adds the output to data\run_log.txt
cd /d "%~dp0"
if not exist data mkdir data
python project.py >> data\run_log.txt 2>&1