"use client";
import { useRef, useState } from "react";

const API_URL = "http://localhost:8080/api";
const POLL_INTERVAL_MS = 3000;
const POLL_TIMEOUT_MS = 5 * 60 * 1000;

const UPLOAD_TONE_CLASSES = {
  progress: "text-[#8b949e]",
  success: "text-green-400",
  error: "text-red-400",
};

export default function Home() {
  const [activeTab, setActiveTab] = useState("home");
  
  const [file, setFile] = useState(null);
  const [uploadStatus, setUploadStatus] = useState({ text: "", tone: "progress" });
  const latestUpload = useRef(0);
  const [chatMessage, setChatMessage] = useState("");
  const [chatHistory, setChatHistory] = useState([]);
  const [isLoading, setIsLoading] = useState(false);

  const handleFileChange = (e) => {
    setFile(e.target.files[0]);
  };

  // The worker processes files in the background, so an accepted upload isn't
  // finished yet: keep checking until it completes or fails.
  const watchDocument = async (id, upload) => {
    const deadline = Date.now() + POLL_TIMEOUT_MS;

    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
      if (latestUpload.current !== upload) return;

      try {
        const res = await fetch(`${API_URL}/documents/${id}`);
        if (!res.ok) continue;

        const { status, lastError } = await res.json();
        if (latestUpload.current !== upload) return;

        if (status === "COMPLETED") {
          setUploadStatus({ text: "Ready! You can now ask questions about this file.", tone: "success" });
          return;
        }
        if (status === "FAILED") {
          // lastError is written by the worker in words meant for the user
          setUploadStatus({
            text: `Processing failed. ${lastError || "The file may be damaged or have no readable text."}`,
            tone: "error",
            retryId: id,
          });
          return;
        }
        // The worker retries temporary errors by itself; say so while it waits
        setUploadStatus({
          text: lastError ? "Processing... (retrying after a temporary problem)" : "Processing...",
          tone: "progress",
        });
      } catch (error) {
        // A brief connection problem shouldn't end the wait, so try again
        console.error(error);
      }
    }

    setUploadStatus({ text: "Still processing. This is taking longer than usual.", tone: "progress" });
  };

  const handleUpload = async () => {
    if (!file) {
      alert("Please select a file first!");
      return;
    }
    const upload = ++latestUpload.current;
    setUploadStatus({ text: "Uploading...", tone: "progress" });
    const formData = new FormData();
    formData.append("file", file);

    try {
      const res = await fetch(`${API_URL}/upload`, {
        method: "POST",
        body: formData,
      });
      if (res.ok) {
        const { id } = await res.json();
        setUploadStatus({ text: "Processing...", tone: "progress" });
        await watchDocument(id, upload);
      } else {
        setUploadStatus({ text: "Upload Failed.", tone: "error" });
      }
    } catch (error) {
      console.error(error);
      setUploadStatus({ text: "⛓️‍💥 Error connecting to server.", tone: "error" });
    }
  };

  const handleRetry = async (id) => {
    const upload = ++latestUpload.current;
    setUploadStatus({ text: "Retrying...", tone: "progress" });

    try {
      const res = await fetch(`${API_URL}/documents/${id}/retry`, { method: "POST" });
      // 409: it isn't FAILED any more (e.g. retried from another tab), so just follow it
      if (res.ok || res.status === 409) {
        setUploadStatus({ text: "Processing...", tone: "progress" });
        await watchDocument(id, upload);
      } else {
        setUploadStatus({ text: "Retry failed. Please try again.", tone: "error", retryId: id });
      }
    } catch (error) {
      console.error(error);
      setUploadStatus({ text: "⛓️‍💥 Error connecting to server.", tone: "error", retryId: id });
    }
  };

  const handleChat = async () => {
    if (!chatMessage.trim()) return;

    const userMsg = { role: "user", text: chatMessage };
    setChatHistory([...chatHistory, userMsg]);
    setIsLoading(true);

    try {
      const res = await fetch(`${API_URL}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: chatMessage }),
      });
      const data = await res.json();
      const aiMsg = { role: "ai", text: data.answer || "⛓️‍💥 Error getting answer." };
      setChatHistory((prev) => [...prev, aiMsg]);
    } catch (error) {
      console.error(error);
      const errorMsg = { role: "ai", text: "⛓️‍💥 Could not reach the OpenAI server." };
      setChatHistory((prev) => [...prev, errorMsg]);
    }

    setChatMessage("");
    setIsLoading(false);
  };

  return (
    <div className="min-h-screen flex flex-col bg-[#0d1117] text-[#e6edf3] font-sans">
      
      {/* HEADER */}
      <header className="flex justify-between items-center px-6 py-4 bg-[#161b22] border-b border-[#30363d]">
        <div className="flex items-center gap-3">
          <img 
            src="/cynapse_vec.svg" 
            alt="Cynapse Logo" 
            className="w-8 h-8" 
          />
          {/* Logo & Title */}
          <h1 className="text-xl font-mono tracking-tight text-[#e6edf3]">
            CYNAPSE
          </h1>
        </div>

        {/* Navigation Tabs */}
        <nav className="flex gap-1">
          <button 
            onClick={() => setActiveTab("home")}
            className={`px-3 py-2 text-sm font-medium rounded-[6px] transition-colors
              ${activeTab === "home" 
                ? "bg-[#21262d] text-[#e6edf3]" 
                : "text-[#7d8590] hover:text-[#e6edf3] hover:bg-[#21262d]"}`}
          >
            Home
          </button>
          <button 
            onClick={() => setActiveTab("about")}
            className={`px-3 py-2 text-sm font-medium rounded-[6px] transition-colors
              ${activeTab === "about" 
                ? "bg-[#21262d] text-[#e6edf3]" 
                : "text-[#7d8590] hover:text-[#e6edf3] hover:bg-[#21262d]"}`}
          >
            About
          </button>
        </nav>
      </header>

      {/* Main content area */}
      <main className="flex-1 w-full max-w-7xl mx-auto p-6">
        
        {/* Home Tab */}
        {activeTab === "home" && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6 h-[calc(100vh-180px)] min-h-[500px]">
            
            {/* Upload Section */}
            <div className="md:col-span-1 bg-[#161b22] border border-[#30363d] rounded-[6px] flex flex-col overflow-hidden">
              <div className="p-4 border-b border-[#30363d] bg-[#21262d]">
                <h2 className="text-sm font-semibold text-[#e6edf3]">📤 Upload</h2>
              </div>
              
              <div className="p-4 flex flex-col gap-4">
                {/* Upload Controls */}
                <div className="p-3 bg-[#0d1117] border border-[#30363d] rounded-[6px]">
                  <input 
                    type="file" 
                    onChange={handleFileChange}
                    className="block w-full text-xs text-[#7d8590] mb-3
                      file:mr-2 file:py-1 file:px-2
                      file:rounded-[4px] file:border-0
                      file:text-xs file:font-semibold
                      file:bg-[#21262d] file:text-[#e6edf3]
                      hover:file:bg-[#30363d]"
                  />
                  <button 
                    onClick={handleUpload}
                    className="w-full h-8 bg-lime-950 hover:bg-lime-900 text-white text-xs font-bold rounded-[6px] border border-[rgba(240,246,252,0.1)] transition-colors">
                    ➕ Add File to Database
                  </button>
                  {uploadStatus.text && (
                    <p aria-live="polite" className={`mt-2 text-xs ${UPLOAD_TONE_CLASSES[uploadStatus.tone]}`}>
                      {uploadStatus.text}
                    </p>
                  )}
                  {uploadStatus.retryId && (
                    <button
                      onClick={() => handleRetry(uploadStatus.retryId)}
                      className="mt-2 w-full h-7 bg-[#21262d] hover:bg-[#30363d] text-[#e6edf3] text-xs font-semibold rounded-[6px] border border-[#30363d] transition-colors">
                      ↻ Retry
                    </button>
                  )}
                </div>
                
                Points to Consider:
                <div className="flex-1 overflow-y-auto">
                  <ul className="space-y-1">
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">💾</span> Max file size: 10MB
                    </li>
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">📄</span> Supported: .pdf, .txt, .md, .csv, .json
                    </li>
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">📷</span> No OCR or image support
                    </li>
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">🔑</span> Please avoid uploading sensitive files
                    </li>
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">⚠️</span> Re-uploading the same file reuses the existing one
                    </li>
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">👤</span> Limit: 1 user session at a time
                    </li>
                    <li className="text-xs font-semibold text-[#7d8590] mb-2">
                      <span className="text-[#7d8590] mr-2">⏱️</span> Rate limit: 1 prompt per 5 seconds
                    </li>
                  </ul>
                </div>
              </div>
            </div>

            {/* Chat Section */}
            <div className="md:col-span-2 bg-[#161b22] border border-[#30363d] rounded-[6px] flex flex-col overflow-hidden">
              <div className="p-4 border-b border-[#30363d] bg-[#21262d]">
                <h2 className="text-sm font-semibold text-[#e6edf3]">💬 Chat</h2>
              </div>

              {/* Chats */}
              <div className="flex-1 overflow-y-auto p-4 space-y-4 bg-[#0d1117]">
                {chatHistory.length === 0 && (
                  <div className="text-center mt-20 text-[#7d8590]">
                    <p>Waiting for some questions.</p>
                  </div>
                )}
                {chatHistory.map((msg, index) => (
                  <div key={index} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                    <div className={`max-w-[85%] p-3 rounded-[6px] text-sm border 
                      ${msg.role === 'user' 
                        ? 'bg-[#161b22] text-[#e6edf3] border-[#30363d]' 
                        : 'bg-[#161b22] text-[#e6edf3] border-[#30363d]'}`}
                    >
                      <div className="text-xs opacity-70 mb-1 font-bold">
                        {msg.role === 'user' ? '👤 You' : 'Cynapse'}
                      </div>
                      <p className="leading-relaxed">{msg.text}</p>
                    </div>
                  </div>
                ))}
                {isLoading && (
                   <div className="flex justify-start">
                     <div className="text-xs text-[#7d8590] animate-pulse ml-2">⏳ Processing...</div>
                   </div>
                )}
              </div>

              {/* Questions*/}
              <div className="p-4 border-t border-[#30363d] bg-[#161b22]">
                <div className="flex gap-2">
                  <input 
                    type="text" 
                    value={chatMessage}
                    onChange={(e) => setChatMessage(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleChat()}
                    placeholder="Ask a question from the database..." 
                    className="flex-1 h-9 px-3 rounded-[6px] bg-[#0d1117] border border-[#30363d] text-sm text-[#e6edf3] placeholder:text-[#7d8590] focus:ring-2 focus:ring-[#1f6feb] focus:border-transparent outline-none transition-all"
                  />
                  <button 
                    onClick={handleChat}
                    disabled={isLoading}
                    className="h-9 px-4 bg-[#21262d] hover:bg-[#30363d] border border-[#30363d] rounded-[6px] text-sm font-medium text-[#e6edf3] transition-colors">
                    🕊️ Send
                  </button>
                </div>
              </div>
            </div>

          </div>
        )}

        {/* About tab*/}
        {activeTab === "about" && (
          <div className="flex flex-col gap-8 animate-in fade-in duration-300">

            <div className="max-w-4xl mx-auto text-center p-10 bg-[#161b22] border border-[#30363d] rounded-[6px]">

              <img 
                src="/cynapse_logo.png" 
                alt="Cynapse Logo" 
                className="mx-auto h-40 w-auto mb-0 opacity-90"
              />

              <h2 className="text-3xl font-bold mb-4 text-[#e6edf3]">Cynapse v1.0.0</h2>

              {/* About */}
              <div className="text-left bg-[#0d1117] border border-[#30363d] rounded-md p-6 mb-10">
                <h3 className="text-xl font-semibold text-[#e6edf3] mb-4">What it Does?</h3>
                <p className="text-[#7d8590] mb-4">
                  Cynapse builds a permanent, searchable knowledge base from your documents. 
                  It remembers every file you upload. You can return 
                  anytime to chat with your entire library and get instant answers without re-uploading files. 
                  It turns your static data into meaningful information which Cynapse understands and can answer queries about.
                </p>
              </div>

              {/* Mechanism */}
              <div className="text-left bg-[#0d1117] border border-[#30363d] rounded-md p-6 mb-10">
                <h3 className="text-xl font-semibold text-[#e6edf3] mb-4">How it Works?</h3>
                <p className="text-[#7d8590] mb-4">
                  The system uses an asynchronous, event-driven architecture to handle heavy AI workloads without blocking the user:
                </p>
                <ul className="list-disc list-inside text-[#7d8590] space-y-2">
                  <li>
                    <strong className="text-[#e6edf3]">Ingestion:</strong> A Spring Boot API Gateway handles uploads and validates traffic.
                  </li>
                  <li>
                    <strong className="text-[#e6edf3]">Async Pipeline:</strong> RabbitMQ decouples the frontend from processing, queuing tasks for independent Python workers.
                  </li>
                  <li>
                    <strong className="text-[#e6edf3]">Persistent RAG:</strong> LangChain converts text into vector embeddings stored permanently in PostgreSQL (pgvector), enabling semantic search across historical data.
                  </li>
                  <li>
                    <strong className="text-[#e6edf3]">Chat Interface:</strong> The user can chat and ask questions from the knowledge base. The chat is supported by OpenAI API.
                  </li>
                </ul>
              </div>

              {/* Tech Stack */}
              <div className="overflow-x-auto mb-12">
                <h3 className="text-xl font-semibold text-[#e6edf3] mb-4">Tech Stack</h3>
                <table className="w-full text-left text-sm text-[#7d8590]">
                  <thead className="bg-[#21262d] text-[#e6edf3] uppercase font-medium">
                    <tr>
                      <th className="px-6 py-3 border-b border-[#30363d]">Component</th>
                      <th className="px-6 py-3 border-b border-[#30363d]">Technology</th>
                      <th className="px-6 py-3 border-b border-[#30363d]">Purpose</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr className="border-b border-[#30363d] hover:bg-[#21262d]">
                      <td className="px-6 py-4 font-medium text-[#e6edf3]">Backend API</td>
                      <td className="px-6 py-4">Java Spring Boot</td>
                      <td className="px-6 py-4">RESTful Gateway & File Mgmt</td>
                    </tr>
                    <tr className="border-b border-[#30363d] hover:bg-[#21262d]">
                      <td className="px-6 py-4 font-medium text-[#e6edf3]">AI Workers</td>
                      <td className="px-6 py-4">Python & LangChain</td>
                      <td className="px-6 py-4">Embeddings & RAG Pipeline</td>
                    </tr>
                    <tr className="border-b border-[#30363d] hover:bg-[#21262d]">
                      <td className="px-6 py-4 font-medium text-[#e6edf3]">Messaging</td>
                      <td className="px-6 py-4">RabbitMQ</td>
                      <td className="px-6 py-4">Asynchronous Task Queue</td>
                    </tr>
                    <tr className="border-b border-[#30363d] hover:bg-[#21262d]">
                      <td className="px-6 py-4 font-medium text-[#e6edf3]">Database</td>
                      <td className="px-6 py-4">PostgreSQL (pgvector)</td>
                      <td className="px-6 py-4">Persistent Vector Storage</td>
                    </tr>
                    <tr className="border-b border-[#30363d] hover:bg-[#21262d]">
                      <td className="px-6 py-4 font-medium text-[#e6edf3]">Frontend</td>
                      <td className="px-6 py-4">Next.js</td>
                      <td className="px-6 py-4">Chat Interface</td>
                    </tr>
                    <tr className="border-b border-[#30363d] hover:bg-[#21262d]">
                      <td className="px-6 py-4 font-medium text-[#e6edf3]">DevOps</td>
                      <td className="px-6 py-4">Docker</td>
                      <td className="px-6 py-4">Containerization</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <h3 className="text-xl font-semibold text-[#e6edf3] mb-4">How Things Interact?</h3>
              <img 
                src="/uml_dockerized.png" 
                alt="Cynapse Logo" 
                className="mx-auto w-auto mb-0 opacity-90 rounded-lg"
              />

            </div>
          </div>
        )}

      </main>

      {/* Footer (common) */}
      <footer className="border-t border-[#30363d] bg-[#161b22] py-8 mt-auto">
        <div className="max-w-6xl mx-auto px-6 flex flex-col md:flex-row justify-between items-center gap-4 text-sm text-[#7d8590]">

          <div className="flex flex-col items-center md:items-start">
            
            <div className="flex items-center gap-2 mb-1">
              <span className="font-semibold text-[#e6edf3]">Cynapse v1.0.0 - Intelligent Document Knowledge Base</span>
            </div>
            
            <span>&copy; Developed by Prabhat Babu</span>
          </div>

          <div className="flex flex-col items-center md:items-end space-y-1">
  
  {/* LinkedIn Link */}
  <a 
    href="https://linkedin.com/in/prabhat-babu" 
    target="_blank" 
    rel="noopener noreferrer"
    className="flex items-center hover:text-blue-400 transition-colors"
  >
    <svg 
      className="w-4 h-4 mr-2" 
      fill="currentColor" 
      viewBox="0 0 24 24" 
      xmlns="http://www.w3.org/2000/svg"
    >
      <path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433c-1.144 0-2.063-.926-2.063-2.065 0-1.138.92-2.063 2.063-2.063 1.14 0 2.064.925 2.064 2.063 0 1.139-.925 2.065-2.064 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"/>
    </svg>
    <span>linkedin.com/in/prabhat-babu</span>
  </a>

  {/* GitHub Link */}
  <a 
    href="https://github.com/PrabhatBabu" 
    target="_blank" 
    rel="noopener noreferrer"
    className="flex items-center hover:text-blue-400 transition-colors"
  >
    <svg 
      className="w-4 h-4 mr-2" 
      fill="currentColor" 
      viewBox="0 0 24 24" 
      xmlns="http://www.w3.org/2000/svg"
    >
      <path d="M12 0c-6.626 0-12 5.373-12 12 0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23.957-.266 1.983-.399 3.003-.404 1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576 4.765-1.589 8.199-6.086 8.199-11.386 0-6.627-5.373-12-12-12z"/>
    </svg>
    <span>github.com/PrabhatBabu</span>
  </a>

</div>
        </div>
      </footer>

    </div>
  );
}