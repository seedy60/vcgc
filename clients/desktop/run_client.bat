@echo off
echo Starting PlayPalace client...
echo.
uv sync
uv run python client.py
pause
