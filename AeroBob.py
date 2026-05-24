import os
import re
import sys
import base64
import threading
import asyncio
import tkinter as tk
from tkinter import messagebox
import cv2
from openpyxl import Workbook

# Dependências nativas do ecossistema Windows 10/11 UWP
from winsdk.windows.media.ocr import OcrEngine
from winsdk.windows.globalization import Language
from winsdk.windows.storage import StorageFile
from winsdk.windows.graphics.imaging import BitmapDecoder

# ==============================================================================
# CONFIGURAÇÃO DE DIRETÓRIO DETERMINÍSTICA (CORREÇÃO NUITKA ONEFILE)
# ==============================================================================
if getattr(sys, 'frozen', False) or "__compiled__" in globals():
    # Em modo compilado (Onefile), sys.argv[0] retém o caminho original do .exe clicado
    APP_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
else:
    # Em modo script Python
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

# ==============================================================================
# INICIALIZAÇÃO BLINDADA DO MOTOR OCR DO WINDOWS
# ==============================================================================
win_engine = OcrEngine.try_create_from_user_profile_languages()

if not win_engine:
    print("[ERRO CRÍTICO] O Windows desta máquina não possui nenhum pacote de OCR instalado.")
    sys.exit(1)

# ==============================================================================
# PONTE ASSÍNCRONA COM O KERNEL DO WINDOWS (WINRT)
# ==============================================================================
async def winrt_ocr_async(img_path):
    """Invoca o motor de OCR embutido no Windows de forma assíncrona."""
    try:
        absolute_path = os.path.abspath(img_path)
        file = await StorageFile.get_file_from_path_async(absolute_path)
        stream = await file.open_async(0)  # 0 = Modo de acesso: Read
        decoder = await BitmapDecoder.create_async(stream)
        software_bitmap = await decoder.get_software_bitmap_async()
        result = await win_engine.recognize_async(software_bitmap)
        return result.text if result else ""
    except Exception as e:
        print(f"[ERRO INTERNO WINRT OCR]: {e}")
        return ""

# ==============================================================================
# 1. MOTOR DE EXTRAÇÃO DE ARQUIVOS (VITREA MHT)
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
        print(f"[ERRO MATRIZ] Falha ao extrair binários de {os.path.basename(doc_path)}: {e}")

    return extracted_paths

# ==============================================================================
# 2. VISÃO COMPUTACIONAL E PROCESSAMENTO GEOMÉTRICO (OPENCV + WINRT)
# ==============================================================================
def parse_image_data(img_path):
    img = cv2.imread(img_path)
    if img is None: return None, False
    h, w, _ = img.shape
    
    top_crop = img[0:int(0.20 * h), 0:w]
    mid_crop = img[int(0.20 * h):int(0.50 * h), 0:w]
    obj_crop_top = img[0:int(0.12 * h), 0:int(0.30 * w)]
    obj_crop_mid = img[int(0.20 * h):int(0.32 * h), 0:int(0.30 * w)]
    
    def clean_and_read(crop_matrix, file_token):
        gray = cv2.cvtColor(crop_matrix, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        
        temp_filename = os.path.join(APP_DIR, f"io_temp_{file_token}.png")
        cv2.imwrite(temp_filename, thresh)
        
        text_parsed = asyncio.run(winrt_ocr_async(temp_filename))
        
        try: os.remove(temp_filename)
        except: pass
        return text_parsed
    
    text_top = clean_and_read(top_crop, "top")
    text_mid = clean_and_read(mid_crop, "mid")
    text_obj_top = clean_and_read(obj_crop_top, "obj_top")
    text_obj_mid = clean_and_read(obj_crop_mid, "obj_mid")
    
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
# 3. ORQUESTRAÇÃO DA PIPELINE (PROCESSAMENTO ISOLADO)
# ==============================================================================
def process_documents(ui_app):
    try:
        files = [f for f in os.listdir(APP_DIR) if f.lower().endswith('.doc') and not f.startswith('~')]
        
        if not files:
            ui_app.after(0, lambda: ui_app.show_error(f"Nenhum arquivo .doc encontrado na pasta raiz:\n{APP_DIR}"))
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
                    ws.title = "Dados Estruturados"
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
                print(f"[AVISO CORRUPÇÃO] Falha no arquivo {doc_name}: {inner_e}")
                continue
                
        ui_app.after(0, lambda: ui_app.show_final_status(processed, skipped, divergences))
    except Exception as e:
        ui_app.after(0, lambda e=e: ui_app.show_error(e))

# ==============================================================================
# INTERFACE GRÁFICA TKINTER (LAYOUT SEGURO)
# ==============================================================================
class AeroBobUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AeroBob Native OCR") 
        self.geometry("500x380")
        self.eval('tk::PlaceWindow . center')
        self.configure(bg="#f8f9fa")
        
        self.btn_frame = tk.Frame(self, bg="#f8f9fa")
        self.btn_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=20)
        self.btn_ok = tk.Button(self.btn_frame, text="OK", command=self.destroy, font=("Segoe UI", 12, "bold"), 
                                bg="#457b9d", fg="white", width=20, state=tk.DISABLED, relief=tk.FLAT, cursor="hand2")
        self.btn_ok.pack(ipady=6)
        
        self.lbl_icon = tk.Label(self, text="❤️", font=("Segoe UI Emoji", 55), bg="#f8f9fa", fg="#e63946")
        self.lbl_icon.pack(pady=(20, 0))
        self.lbl_status = tk.Label(self, text="Extraindo dados (WinRT)...", font=("Segoe UI", 16, "bold"), bg="#f8f9fa", fg="#1d3557")
        self.lbl_status.pack(pady=(0, 5))
        self.lbl_details = tk.Label(self, text="Processando matrizes de imagem via Windows API.", font=("Segoe UI", 11), 
                                    bg="#f8f9fa", fg="#457b9d", justify=tk.CENTER, wraplength=460)
        self.lbl_details.pack(pady=5, fill=tk.BOTH, expand=True)
        
        threading.Thread(target=process_documents, args=(self,), daemon=True).start()

    def show_final_status(self, processed, skipped, divergences):
        if processed == 0 and skipped > 0:
            self.lbl_icon.config(text="✅\n❌", font=("Segoe UI Emoji", 35), fg="#1d3557")
            self.lbl_status.config(text="Processo Concluído", fg="#1d3557")
            self.lbl_details.config(text=f"Planilhas não geradas.\nMotivo: Os arquivos .xlsx já existem na pasta ({skipped} ignorado(s)).", fg="#e63946")
            self.btn_ok.config(state=tk.NORMAL, bg="#457b9d")
            return
        if processed == 0 and skipped == 0:
            self.show_error("Nenhum dado válido extraído dos laudos.")
            return

        self.lbl_icon.config(text="✅", font=("Segoe UI Emoji", 55), fg="#2a9d8f")
        self.lbl_status.config(text="Concluído com Sucesso!", fg="#2a9d8f")
        
        detail = f"Laudos convertidos: {processed}\n" + (f"Ignorados: {skipped} (Planilha já existia)\n" if skipped > 0 else "")
        if divergences > 0:
            self.lbl_icon.config(text="⚠️", fg="#f4a261")
            self.lbl_status.config(text="Concluído com Alertas", fg="#e76f51")
            detail += f"\nAtenção: {divergences} linha(s) divergem na leitura. Verifique as células 'DIVERGE' no Excel."
            self.btn_ok.config(bg="#e76f51")
        self.lbl_details.config(text=detail)
        self.btn_ok.config(state=tk.NORMAL)
        
    def show_error(self, err_msg):
        self.lbl_icon.config(text="💔", font=("Segoe UI Emoji", 55), fg="#d62828")
        self.lbl_status.config(text="Falha de Execução", fg="#d62828")
        self.lbl_details.config(text=f"Erro Técnico:\n{str(err_msg)[:120]}", fg="#d62828")
        self.btn_ok.config(state=tk.NORMAL, bg="#d62828")

if __name__ == "__main__":
    AeroBobUI().mainloop()