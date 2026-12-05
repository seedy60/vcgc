@echo off
echo Starting PlayPalace server...
echo.
uv sync
uv run python main.py
pause
