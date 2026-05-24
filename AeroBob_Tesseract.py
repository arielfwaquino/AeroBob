import os
import re
import sys
import base64
import threading
import tkinter as tk
import cv2
import pytesseract
from openpyxl import Workbook

# ==============================================================================
# CONFIGURAÇÃO DE CAMINHOS BLINDADA (SEM _MEIPASS)
# ==============================================================================
# Garante que o programa sempre olhe para a pasta onde ele fisicamente reside
if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

# Acoplamento do Tesseract via Variável de Ambiente do SO
TESS_DIR = os.path.join(APP_DIR, "Tesseract-OCR")
TESS_EXE = os.path.join(TESS_DIR, "tesseract.exe")
# Barras invertidas convertidas para evitar bugs no motor C++ do Tesseract
TESS_DATA = os.path.join(TESS_DIR, "tessdata").replace("\\", "/")

if os.path.exists(TESS_EXE):
    pytesseract.pytesseract.tesseract_cmd = TESS_EXE
    os.environ["TESSDATA_PREFIX"] = TESS_DATA
    print(f"[OK] Tesseract acoplado em: {TESS_EXE}")
else:
    print(f"[ERRO CRÍTICO] tesseract.exe ausente em: {TESS_DIR}")

# ==============================================================================
# 1. MOTOR DE EXTRAÇÃO (VITREA MHT)
# ==============================================================================
def extract_images_securely(doc_path):
    extracted_paths = []
    try:
        with open(doc_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        jpg_matches = re.findall(r'(/9j/[A-Za-z0-9+/=\s]{2000,})', content)
        png_matches = re.findall(r'(iVBORw0KGgo[A-Za-z0-9+/=\s]{2000,})', content)
        all_matches = [('jpg', m) for m in jpg_matches] + [('png', m) for m in png_matches]

        for i, (ext, b64_raw) in enumerate(all_matches):
            clean_b64 = re.sub(r'\s+', '', b64_raw)
            padding = len(clean_b64) % 4
            if padding: clean_b64 += '=' * (4 - padding)
            
            try:
                img_bytes = base64.b64decode(clean_b64)
                if len(img_bytes) < 20480: continue
                if ext == 'jpg' and b'\xff\xd9' not in img_bytes[-50:]: continue
                if ext == 'png' and b'IEND' not in img_bytes[-50:]: continue

                img_name = f"{os.path.basename(doc_path)}-PAGE_{len(extracted_paths)+1:02d}.{ext}"
                img_path = os.path.join(APP_DIR, img_name) 
                
                with open(img_path, 'wb') as out_f:
                    out_f.write(img_bytes)
                extracted_paths.append(img_path)
            except Exception: pass
    except Exception as e:
        print(f"[ERRO] Falha ao ler {os.path.basename(doc_path)}: {e}")

    return extracted_paths

# ==============================================================================
# 2. VISÃO COMPUTACIONAL E OCR
# ==============================================================================
def parse_image_data(img_path):
    img = cv2.imread(img_path)
    if img is None: return None, False
    h, w, _ = img.shape
    
    top_crop = img[0:int(0.20 * h), 0:w]
    mid_crop = img[int(0.20 * h):int(0.50 * h), 0:w]
    obj_crop_top = img[0:int(0.12 * h), 0:int(0.30 * w)]
    obj_crop_mid = img[int(0.20 * h):int(0.32 * h), 0:int(0.30 * w)]
    
    tess_config = '--psm 6'
    
    def clean_for_ocr(crop):
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return pytesseract.image_to_string(thresh, config=tess_config)
    
    text_top, text_mid = clean_for_ocr(top_crop), clean_for_ocr(mid_crop)
    text_obj_top, text_obj_mid = clean_for_ocr(obj_crop_top), clean_for_ocr(obj_crop_mid)
    
    def extract_field(regex, text_block):
        match = re.search(regex, text_block, re.IGNORECASE)
        return re.sub(r'\s+', ' ', match.group(1).strip()) if match else None

    def extract_id_topografico(text_block):
        for token in text_block.split():
            token = token.strip()
            if len(token) >= 3 and any(char.isdigit() for char in token): return token
        return None

    rx_vaso    = r'(LAD|LCX|RCA)'
    rx_faixa   = r'Faixa[^\-\d]*([\-\d]+\s*[aA]\s*[\-\d]+)'
    rx_media   = r'M[ée]dia[^\-\d]*([\-\d\,\.]+)'
    rx_mediana = r'Mediana[^\-\d]*([\-\d\,\.]+)'
    rx_raio    = r'Raio[^\d]*([\d\,\.]+)'
    rx_dp      = r'DP[^\-\d]*([\-\d\,\.]+)'
    rx_vol     = r'Volume[^\d]*([\d\,\.]+)'

    data_top = {"Objeto": extract_id_topografico(text_obj_top), "Vaso": extract_field(rx_vaso, text_top), "Faixa (HU)": extract_field(rx_faixa, text_top), "Raio (mm)": extract_field(rx_raio, text_top)}
    data_mid = {"Objeto": extract_id_topografico(text_obj_mid), "Vaso": extract_field(rx_vaso, text_mid), "Faixa (HU)": extract_field(rx_faixa, text_mid), "Média (HU)": extract_field(rx_media, text_mid), "Mediana (HU)": extract_field(rx_mediana, text_mid), "Raio (mm)": extract_field(rx_raio, text_mid), "DP (HU)": extract_field(rx_dp, text_mid), "Volume (ml)": extract_field(rx_vol, text_mid)}
    
    divergence_found = False

    def get_best(key):
        nonlocal divergence_found
        v1, v2 = data_top.get(key), data_mid.get(key)
        if v1 and v2:
            if v1.lower() == v2.lower(): return v1
            divergence_found = True
            return f"DIVERGE: {v1} vs {v2}"
        return v1 or v2 or "???"
        
    final_data = {
        "Objeto": get_best("Objeto"), "Vaso": get_best("Vaso"), "Faixa (HU)": get_best("Faixa (HU)"),
        "Média (HU)": get_best("Média (HU)"), "Mediana (HU)": get_best("Mediana (HU)"),
        "Raio (mm)": get_best("Raio (mm)"), "DP (HU)": get_best("DP (HU)"), "Volume (ml)": get_best("Volume (ml)")
    }
    
    dados_validos = [v for v in final_data.values() if v and v != "???"]
    if len(dados_validos) > 0: return final_data, divergence_found
    return None, False

# ==============================================================================
# 3. ORQUESTRAÇÃO DE PROCESSOS (Sem Pandas, Com Isolamento de Falhas)
# ==============================================================================
def process_documents(ui_app):
    try:
        files = [f for f in os.listdir(APP_DIR) if f.lower().endswith('.doc') and not f.startswith('~')]
        
        if not files:
            ui_app.after(0, lambda: ui_app.show_error(f"Nenhum arquivo .doc encontrado em:\n{APP_DIR}"))
            return
            
        processed, skipped, divergences = 0, 0, 0

        for doc_name in files:
            try:
                base_name = os.path.splitext(doc_name)[0]
                excel_path = os.path.join(APP_DIR, f"{base_name}.xlsx")
                
                if os.path.exists(excel_path): 
                    skipped += 1
                    continue 
                    
                doc_path = os.path.join(APP_DIR, doc_name)
                image_paths = extract_images_securely(doc_path)
                if not image_paths: continue
                    
                rows = []
                for img_path in image_paths:
                    row_data, has_divergence = parse_image_data(img_path)
                    if row_data: 
                        rows.append(row_data)
                        if has_divergence: divergences += 1
                    try: os.remove(img_path)
                    except: pass
                
                if rows:
                    wb = Workbook()
                    ws = wb.active
                    ws.append(["Objeto", "Vaso", "Faixa (HU)", "Média (HU)", "Mediana (HU)", "Raio (mm)", "DP (HU)", "Volume (ml)"])
                    for r in rows:
                        ws.append([r.get(k, "???") for k in ["Objeto", "Vaso", "Faixa (HU)", "Média (HU)", "Mediana (HU)", "Raio (mm)", "DP (HU)", "Volume (ml)"]])
                    
                    ws.column_dimensions['C'].width = 16
                    ws.column_dimensions['D'].width = 16
                    ws.column_dimensions['E'].width = 16
                    ws.column_dimensions['A'].width = 12
                    ws.column_dimensions['F'].width = 12
                    ws.column_dimensions['G'].width = 12
                    ws.column_dimensions['H'].width = 12
                    
                    wb.save(excel_path)
                    processed += 1
            except Exception as inner_e:
                print(f"[AVISO] Falha ao processar {doc_name}: {inner_e}")
                continue
                
        ui_app.after(0, lambda: ui_app.show_final_status(processed, skipped, divergences))
    except Exception as e:
        ui_app.after(0, lambda e=e: ui_app.show_error(e))

# ==============================================================================
# INTERFACE GRÁFICA (Anti-Esmagamento de Layout)
# ==============================================================================
class AeroBobUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AeroBob Ultimate") 
        self.geometry("500x380")
        self.eval('tk::PlaceWindow . center')
        self.configure(bg="#f8f9fa")
        
        # Botão renderizado primeiro (No bottom) para nunca ser esmagado
        self.btn_frame = tk.Frame(self, bg="#f8f9fa")
        self.btn_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=20)
        self.btn_ok = tk.Button(self.btn_frame, text="OK", command=self.destroy, font=("Segoe UI", 12, "bold"), 
                                bg="#457b9d", fg="white", width=20, state=tk.DISABLED, relief=tk.FLAT, cursor="hand2")
        self.btn_ok.pack(ipady=6)
        
        self.lbl_icon = tk.Label(self, text="❤️", font=("Segoe UI Emoji", 55), bg="#f8f9fa", fg="#e63946")
        self.lbl_icon.pack(pady=(20, 0))
        self.lbl_status = tk.Label(self, text="Extraindo dados...", font=("Segoe UI", 16, "bold"), bg="#f8f9fa", fg="#1d3557")
        self.lbl_status.pack(pady=(0, 5))
        self.lbl_details = tk.Label(self, text="Aguarde o processamento.", font=("Segoe UI", 11), 
                                    bg="#f8f9fa", fg="#457b9d", justify=tk.CENTER, wraplength=460)
        self.lbl_details.pack(pady=5, fill=tk.BOTH, expand=True)
        
        threading.Thread(target=process_documents, args=(self,), daemon=True).start()

    def show_final_status(self, processed, skipped, divergences):
        if processed == 0 and skipped > 0:
            self.lbl_icon.config(text="✅\n❌", font=("Segoe UI Emoji", 35), fg="#1d3557")
            self.lbl_status.config(text="Processo Concluído", fg="#1d3557")
            self.lbl_details.config(text=f"Tabelas não criadas.\nMotivo: Os arquivos .xlsx já existem na pasta ({skipped} ignorado(s)).", fg="#e63946")
            self.btn_ok.config(state=tk.NORMAL, bg="#457b9d")
            return
        if processed == 0 and skipped == 0:
            self.show_error("Nenhum dado válido extraído.")
            return

        self.lbl_icon.config(text="✅", font=("Segoe UI Emoji", 55), fg="#2a9d8f")
        self.lbl_status.config(text="Concluído!", fg="#2a9d8f")
        
        detail = f"Arquivos extraídos: {processed}\n" + (f"Ignorados: {skipped} (.xlsx já existiam)\n" if skipped > 0 else "")
        if divergences > 0:
            self.lbl_icon.config(text="⚠️", fg="#f4a261")
            self.lbl_status.config(text="Concluído com Alertas", fg="#e76f51")
            detail += f"\nAtenção: {divergences} linha(s) divergem na leitura. Verifique as células 'DIVERGE'."
            self.btn_ok.config(bg="#e76f51")
        self.lbl_details.config(text=detail)
        self.btn_ok.config(state=tk.NORMAL)
        
    def show_error(self, err_msg):
        self.lbl_icon.config(text="💔", font=("Segoe UI Emoji", 55), fg="#d62828")
        self.lbl_status.config(text="Falha Crítica", fg="#d62828")
        self.lbl_details.config(text=f"Erro Técnico:\n{str(err_msg)[:100]}", fg="#d62828")
        self.btn_ok.config(state=tk.NORMAL, bg="#d62828")

if __name__ == "__main__":
    app = AeroBobUI()
    app.mainloop()
