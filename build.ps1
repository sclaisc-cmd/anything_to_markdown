$ErrorActionPreference = "Stop"

& .\.venv\Scripts\pyinstaller.exe `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name AnythingToMarkdown `
    --collect-all markitdown `
    --collect-all customtkinter `
    --collect-all darkdetect `
    --collect-all magika `
    --collect-all onnxruntime `
    --collect-all pdfminer `
    --collect-all mammoth `
    --collect-all openpyxl `
    --collect-all xlrd `
    --collect-all pptx `
    main.py
