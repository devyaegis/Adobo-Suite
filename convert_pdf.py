const fs = require('fs');
const path = require('path');
const pdf = require('pdf-parse'); // Fast layout extraction

// Get file paths from Docker arguments
const winPath = process.argv[2];
if (!winPath) {
    console.log("Error: No PDF path provided.");
    process.exit(1);
}

// Convert absolute Windows path to local workspace path if needed
const filename = path.basename(winPath);
const docTitle = path.basename(winPath, '.pdf');
const cleanTitle = docTitle.replace(/\s+/g, '_');
const outputDir = path.join(__dirname, '2-research-writer');
const outputPath = path.join(outputDir, `${cleanTitle}.md`);

// Look for the file in the workspace directory
const localPdfPath = path.join(__dirname, 'PDF', filename);

if (!fs.existsSync(localPdfPath)) {
    console.log(`[!] Error: Place your PDF inside the 'PDF' folder first.`);
    process.exit(1);
}

console.log(`[*] Extracting text from ${filename}...`);

let dataBuffer = fs.readFileSync(localPdfPath);
pdf(dataBuffer).then(function(data) {
    let mdContent = `---\ntitle: "${docTitle}"\ntype: literature_note\ntags: [research, pdf_import]\n---\n\n# ${docTitle}\n\n${data.text}`;
    
    if (!fs.existsSync(outputDir)) fs.mkdirSync(outputDir);
    fs.writeFileSync(outputPath, mdContent, 'utf8');
    
    console.log(`[✔] Successfully converted and saved to: ./2-research-writer/${cleanTitle}.md`);
}).catch(err => {
    console.log("[!] Conversion failed: ", err.message);
});