"""Backward compatibility shim delegating to app.__main__."""
import asyncio
from app.__main__ import main

if __name__ == "__main__":
    asyncio.run(main())
