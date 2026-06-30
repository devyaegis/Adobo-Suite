const fs = require('fs');
const path = require('path');
const readline = require('readline');

const mdFileArg = process.argv[2];
const modelName = 'Llama-Writer';
const historyFile = path.join(__dirname, `${modelName}_memory.json`);

if (!mdFileArg) {
    console.log("\x1b[31m[!] Missing parameter. Usage: node analyze_md.js <path_to_markdown_file>\x1b[0m");
    process.exit(1);
}

// Resolve path inside the Docker container (/workspace/2-research-writer/...)
const mdPath = path.resolve(__dirname, mdFileArg);
if (!fs.existsSync(mdPath)) {
    console.log(`\x1b[31m[!] Markdown file not found at: ${mdPath}\x1b[0m`);
    process.exit(1);
}

// Ingest the target markdown payload text 
const docContent = fs.readFileSync(mdPath, 'utf8');
const docTitle = path.basename(mdPath, '.md');

// Core internal memory management array setup
let conversationHistory = [];
if (fs.existsSync(historyFile)) {
    try { conversationHistory = JSON.parse(fs.readFileSync(historyFile, 'utf8')); } catch (e) { conversationHistory = []; }
}

const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
console.log(`\n\x1b[34m========================================================\x1b[0m`);
console.log(`\x1b[36m📚 DOCUMENT RESEARCHER: Ingested File -> [${docTitle}]\x1b[0m`);
console.log(`\x1b[90mInstructions: Ask specific questions about this paper, request citation drafts,\x1b[0m`);
console.log(`\x1b[90mor type 'exit' to cleanly step away.\x1b[0m`);
console.log(`\x1b[34m========================================================\x1b[0m\n`);

function promptUser() {
    rl.question('\x1b[35m[Research Prompt] >>> \x1b[0m', async (input) => {
        const cleanInput = input.trim();
        
        if (cleanInput.toLowerCase() === 'exit') {
            rl.close();
            return;
        }
        
        if (!cleanInput) { promptUser(); return; }

        const structuredPayload = `Document Context Title: [${docTitle}]\n` +
                                    `User Query: ${cleanInput}\n\n` +
                                    `--- BEGIN DOCUMENT TEXT ---\n${docContent}\n--- END DOCUMENT TEXT ---`;

        conversationHistory.push({ role: 'user', content: `[Querying Document: ${docTitle}] ${cleanInput}` });

        let executionPayload = [...conversationHistory];
        executionPayload[executionPayload.length - 1] = { role: 'user', content: structuredPayload };

        process.stdout.write("\x1b[33m[*] Synthesizing data inputs and drafting responses...\x1b[0m\r");

        try {
            const response = await fetch('http://ollama-backend:11434/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ model: modelName, messages: executionPayload, stream: false })
            });
            
            const data = await response.json();
            
            if (data.error) {
                console.log(`\n\x1b[31m[!] Backend Error: ${data.error}\x1b[0m\n`);
            } else {
                const reply = data.message.content;
                process.stdout.write("                                                            \r");
                console.log(`\n${reply}\n`);
                conversationHistory.push({ role: 'assistant', content: reply });
                fs.writeFileSync(historyFile, JSON.stringify(conversationHistory, null, 2));
            }
        } catch (err) {
            console.log(`\n\x1b[31m[!] Backend communication failure: ${err.message}\x1b[0m\n`);
        }

        promptUser();
    });
}

promptUser();