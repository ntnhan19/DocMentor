// src/features/chat/components/HeroChat.tsx
import React, { useState } from "react";
import { FiSend, FiLoader } from "react-icons/fi";

interface HeroChatProps {
  onStartChat: (message: string) => Promise<void>;
}

const HeroChat: React.FC<HeroChatProps> = ({ onStartChat }) => {
  const [inputValue, setInputValue] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputValue.trim() || isLoading) return;
    setIsLoading(true);
    await onStartChat(inputValue);
    setIsLoading(false);
  };

  return (
    <div className="flex flex-col items-center justify-center h-full px-6 text-center max-w-3xl mx-auto">
      <div className="mb-10 animate-fade-in">
        <div className="inline-flex items-center gap-2 px-3.5 py-1.5 mb-5 rounded-full bg-indigo-500/10 border border-indigo-500/20 text-[12px] font-medium text-indigo-300">
          <span className="w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
          Hybrid RAG • Gemini AI
        </div>
        <h1 className="mb-4 text-5xl md:text-6xl font-bold tracking-tight bg-gradient-to-b from-white via-zinc-100 to-zinc-400 bg-clip-text text-transparent">
          DocMentor
        </h1>
        <p className="max-w-lg mx-auto text-[16px] text-zinc-400 font-normal leading-relaxed">
          Trợ lý AI học tập thông minh. Chọn tài liệu ở thanh bên phải và đặt câu hỏi để bắt đầu khám phá.
        </p>
      </div>

      <div className="w-full max-w-2xl animate-fade-in">
        <form onSubmit={handleSubmit} className="relative group">
          <input
            type="text"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            placeholder="Bạn muốn tìm hiểu gì hôm nay?"
            className="w-full bg-[#14141c]/90 backdrop-blur-xl border border-white/10 rounded-2xl pl-6 pr-16 py-5 text-[16px] text-zinc-100 shadow-[0_24px_60px_-15px_rgba(0,0,0,0.8)] focus:border-indigo-500/50 focus:ring-4 focus:ring-indigo-500/10 focus:outline-none transition-all placeholder:text-zinc-500"
            disabled={isLoading}
          />
          <button
            type="submit"
            disabled={!inputValue.trim() || isLoading}
            className="absolute p-3 text-white transition-all -translate-y-1/2 right-3 top-1/2 bg-indigo-500 rounded-xl hover:bg-indigo-400 active:scale-95 disabled:opacity-30 disabled:bg-zinc-700 shadow-lg shadow-indigo-500/20"
          >
            {isLoading ? (
              <FiLoader className="w-4 h-4 animate-spin" />
            ) : (
              <FiSend className="w-4 h-4" />
            )}
          </button>
        </form>

        {/* Suggestion Quick Chips */}
        <div className="flex flex-wrap justify-center gap-2.5 mt-6">
          {[
            "Tóm tắt các ý chính của tài liệu",
            "Liệt kê các khái niệm quan trọng",
            "So sánh các phương pháp trong bài",
          ].map((chip) => (
            <button
              key={chip}
              type="button"
              onClick={() => setInputValue(chip)}
              className="px-4 py-2 rounded-xl bg-[#14141c] border border-white/[0.08] text-[13px] text-zinc-400 hover:text-zinc-100 hover:border-indigo-500/35 hover:bg-[#1a1a25] transition-all font-medium"
            >
              {chip}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};

export default HeroChat;
