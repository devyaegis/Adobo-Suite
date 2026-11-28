const readline = require('readline');
const fs = require('fs');
const path = require('path');

// Read the mode/model requested by the launcher (default to Llama-Writer)
const modelName = process.argv[2] || 'Llama-Writer';
const historyFile = path.join(__dirname, `${modelName}_memory.json`);

// Load existing chat memory or start a brand new profile
let conversationHistory = [];
if (fs.existsSync(historyFile)) {
    try { conversationHistory = JSON.parse(fs.readFileSync(historyFile, 'utf8')); } catch (e) { conversationHistory = []; }
}

const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
console.log(`\x1b[36m=== ${modelName} Terminal Mode (With Persistent Memory) ===\x1b[0m`);
console.log(`\x1b[90mType 'exit' to quit or 'clear' to wipe this agent's brain.\x1b[0m\n`);

function askQuestion() {
    rl.question('\x1b[32m>>> \x1b[0m', async (userInput) => {
        const cleanInput = userInput.trim();
        
        if (cleanInput.toLowerCase() === 'exit') {
            rl.close();
            return;
        }
        
        if (cleanInput.toLowerCase() === 'clear') {
            fs.writeFileSync(historyFile, JSON.stringify([], null, 2));
            conversationHistory = [];
            console.log(`\x1b[31m[Memory cleared for ${modelName}]\x1b[0m\n`);
            askQuestion();
            return;
        }

        if (!cleanInput) { askQuestion(); return; }

        // Append the user's input to the permanent historical state
        conversationHistory.push({ role: 'user', content: cleanInput });

        try {
            // Send the entire tracked history array straight down into the Ollama container endpoint
            const response = await fetch((process.env.OLLAMA_HOST || 'http://ollama-backend:11434').replace(/\/$/, '') + '/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ model: modelName, messages: conversationHistory, stream: false })
            });
            
            const data = await response.json();
            const assistantReply = data.message.content;

            // Display reply and update memory data
            console.log(`\n${assistantReply}\n`);
            conversationHistory.push({ role: 'assistant', content: assistantReply });
            
            // Instantly sync the chat block to your hard drive file
            fs.writeFileSync(historyFile, JSON.stringify(conversationHistory, null, 2));
        } catch (error) {
            console.log(`\x1b[31mError communicating with backend: ${error.message}\x1b[0m`);
        }

        askQuestion();
    });
}

askQuestion();