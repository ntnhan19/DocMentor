// src/features/chat/components/ChatInput.tsx
import React, { useState } from "react";
import { useDocumentStatus } from "@/hooks/useDocumentStatus";
import { FiLoader, FiSend } from "react-icons/fi";

interface ChatInputProps {
  onSendMessage: (message: string) => void;
  isLoading: boolean;
  selectedDocuments?: Array<{ id: string; title: string }>;
}

export const ChatInput: React.FC<ChatInputProps> = ({
  onSendMessage,
  isLoading,
  selectedDocuments = [],
}) => {
  const [inputValue, setInputValue] = useState("");
  const { isProcessing } = useDocumentStatus(selectedDocuments);
  const isDisabled = isLoading || isProcessing;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (inputValue.trim() && !isDisabled) {
      onSendMessage(inputValue.trim());
      setInputValue("");
    }
  };

  return (
    <div className="px-4 pt-3 pb-5 border-t border-white/[0.06] bg-[#09090b]/85 backdrop-blur-xl">
      {/* Processing Indicator */}
      {isProcessing && (
        <div className="mb-3 flex items-center gap-2 text-[12px] font-medium text-indigo-300 bg-indigo-500/10 px-3.5 py-1.5 rounded-full animate-pulse w-fit border border-indigo-500/25">
          <FiLoader className="animate-spin" /> DocMentor đang đọc tài liệu...
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="max-w-4xl mx-auto relative flex items-center gap-2 bg-[#14141c] border border-white/10 rounded-2xl p-1.5 transition-all focus-within:border-indigo-500/45 focus-within:ring-4 focus-within:ring-indigo-500/10 shadow-xl"
      >
        <input
          type="text"
          value={inputValue}
          onChange={(e) => setInputValue(e.target.value)}
          placeholder={
            isProcessing ? "Đang xử lý dữ liệu..." : "Hỏi về nội dung tài liệu..."
          }
          className="flex-1 px-4 py-3 text-[15px] text-zinc-100 bg-transparent outline-none placeholder:text-zinc-500 disabled:opacity-50"
          disabled={isDisabled}
        />

        <button
          type="submit"
          disabled={isDisabled || !inputValue.trim()}
          className="p-3 bg-indigo-500 text-white rounded-xl hover:bg-indigo-400 disabled:opacity-30 disabled:bg-zinc-700 transition-all shadow-md active:scale-95 group"
        >
          {isLoading ? (
            <FiLoader className="w-5 h-5 animate-spin" />
          ) : (
            <FiSend className="w-5 h-5 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-transform" />
          )}
        </button>
      </form>

      <p className="text-[10px] text-apple-text-secondary/40 text-center mt-4 font-medium tracking-tight uppercase">
        AI có thể có sai sót. Hãy xác thực lại thông tin quan trọng.
      </p>
    </div>
  );
};
