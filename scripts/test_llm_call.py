import importlib.util
import traceback
import sys

# Ensure repo root is on sys.path so package imports inside the module resolve
sys.path.insert(0, r"C:/Users/katie/Desktop/grant proposal/proposal-tool-fci")

path = r"C:/Users/katie/Desktop/grant proposal/proposal-tool-fci/backend/app/llm/llm_utils.py"
spec = importlib.util.spec_from_file_location("llm_utils_local", path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

try:
    mod._call_chat_json('sk-or-FAKE', 'system', {'x': 1}, temperature=0.1)
except Exception:
    traceback.print_exc()
