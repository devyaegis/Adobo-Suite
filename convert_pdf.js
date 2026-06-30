const fs = require("fs");
const path = require("path");
const PDFParser = require("pdf2json");

const filename = process.argv[2];
if (!filename) {
    console.log("Error: No PDF filename provided.");
    process.exit(1);
}

const cleanTitle = path.basename(filename, ".pdf").replace(/\s+/g, "_");
const localPdfPath = path.join(__dirname, "PDF", filename);
const outputDir = path.join(__dirname, "2-research-writer");
const outputPath = path.join(outputDir, `${cleanTitle}.md`);

if (!fs.existsSync(localPdfPath)) {
    console.log(`[!] Error: Could not find "${filename}" inside the PDF folder.`);
    process.exit(1);
}

console.log(`[*] Extracting text layout from ${filename}...`);

// Instantiate the modern parser engine using 'new' explicitly
const pdfParser = new PDFParser(this, 1); // 1 = text-only extraction mode

pdfParser.on("pdfParser_dataError", errData => {
    console.log("[!] Conversion failed: " + errData.parserError.message);
});

pdfParser.on("pdfParser_dataReady", pdfData => {
    // pdf2json extracts text blocks cleanly
    let rawText = pdfParser.getRawTextContent();
    
    // Build clean structured Markdown document
    let mdContent = `---\n` +
                    `title: "${path.basename(filename, ".pdf")}"\n` +
                    `type: literature_note\n` +
                    `tags: [research, pdf_import]\n` +
                    `---\n\n` +
                    `# ${path.basename(filename, ".pdf")}\n\n` +
                    rawText;

    if (!fs.existsSync(outputDir)) fs.mkdirSync(outputDir);
    fs.writeFileSync(outputPath, mdContent, "utf8");
    
    console.log(`[✔] Successfully converted and saved to: ./2-research-writer/${cleanTitle}.md`);
});

// Fire off the parsing loop
pdfParser.loadPDF(localPdfPath);