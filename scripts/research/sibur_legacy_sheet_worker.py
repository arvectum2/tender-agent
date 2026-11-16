"""Isolated, bounded value-only XLS/XLSB reader. No formula or macro execution."""
import hashlib,json,sys,zipfile
from pathlib import Path

MAX_CELLS=300000
MAX_CHARS=1000000
MAX_ROWS=50000
MAX_COLS=1024
MAX_SHEETS=100

def read(path,expected):
    raw=path.read_bytes()
    if len(raw)>25*1024**2 or hashlib.sha256(raw).hexdigest()!=expected:raise ValueError('input integrity or size')
    parts=[];cells=chars=0
    def add(name,rows):
        nonlocal cells,chars
        lines=[]
        for i,row in enumerate(rows):
            if i>=MAX_ROWS or len(row)>MAX_COLS:raise ValueError('row or column bound')
            cells+=len(row)
            if cells>MAX_CELLS:raise ValueError('cell bound')
            line='\t'.join('' if x is None else str(x) for x in row);chars+=len(line)+1
            if chars>MAX_CHARS:raise ValueError('text bound')
            lines.append(line)
        parts.append([name,'\n'.join(lines)])
    if path.suffix=='.xls':
        import xlrd
        if not raw.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):raise ValueError('not OLE XLS')
        book=xlrd.open_workbook(file_contents=raw,on_demand=True,ragged_rows=True)
        try:
            if book.nsheets>MAX_SHEETS:raise ValueError('sheet bound')
            for i in range(book.nsheets):
                sheet=book.sheet_by_index(i)
                if sheet.nrows>MAX_ROWS or sheet.ncols>MAX_COLS:raise ValueError('sheet dimension bound')
                add(sheet.name,(sheet.row_values(j) for j in range(sheet.nrows)))
                book.unload_sheet(i)
        finally:book.release_resources()
    elif path.suffix=='.xlsb':
        import pyxlsb
        with zipfile.ZipFile(path) as z:
            infos=z.infolist()
            if len(infos)>3000 or sum(i.file_size for i in infos)>100000000 or any(i.flag_bits&1 for i in infos) or len({i.filename for i in infos})!=len(infos):raise ValueError('archive bound or encryption')
        with pyxlsb.open_workbook(str(path)) as book:
            if len(book.sheets)>MAX_SHEETS:raise ValueError('sheet bound')
            for i,name in enumerate(book.sheets,1):
                with book.get_sheet(i) as sheet:
                    if sheet.dimension is None or sheet.dimension.c+sheet.dimension.w>MAX_COLS or sheet.dimension.h>MAX_ROWS:raise ValueError('sheet dimension bound')
                    add(name,([c.v for c in row] for row in sheet.rows(sparse=True)))
    else:raise ValueError('unsupported spreadsheet')
    return parts

if __name__=='__main__':
    try:print(json.dumps({'status':'extracted','parts':read(Path(sys.argv[1]),sys.argv[2])},ensure_ascii=False))
    except Exception as e:print(json.dumps({'status':'review','reason':str(e)[:200],'parts':[]}))
