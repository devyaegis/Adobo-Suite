import sys
import os
import pymupdf4llm

if len(sys.argv) < 2:
    print("Error: No PDF filename provided.")
    sys.exit(1)

filename = sys.argv[1]
# Setup paths
workspace_dir = os.path.dirname(os.path.abspath(__file__))
pdf_path = os.path.join(workspace_dir, "PDF", filename)
clean_title = os.path.splitext(filename)[0].replace(" ", "_")
output_dir = os.path.join(workspace_dir, "2-research-writer")
output_path = os.path.join(output_dir, f"{clean_title}.md")

if not os.path.exists(pdf_path):
    print(f"[!] Error: Could not find '{filename}' inside the PDF folder.")
    sys.exit(1)

print(f"[*] Initializing PyMuPDF4LLM engine...")
print(f"[*] Extracting advanced layout from {filename} (This may take a moment)...")

try:
    # This single line handles tables, columns, and formatting
    md_text = pymupdf4llm.to_markdown(pdf_path)
    
    # Build clean frontmatter
    frontmatter = f"---\ntitle: \"{os.path.splitext(filename)[0]}\"\ntype: literature_note\ntags: [research, pdf_import, advanced_extract]\n---\n\n# {os.path.splitext(filename)[0]}\n\n"
    
    os.makedirs(output_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(frontmatter + md_text)
        
    print(f"[✔] Successfully mapped and saved to: ./2-research-writer/{clean_title}.md")
except Exception as e:
    print(f"[!] Conversion failed: {str(e)}")