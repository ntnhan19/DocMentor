import React, { useState, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { FiEdit2, FiX, FiExternalLink } from "react-icons/fi";

import { documentService } from "@/services/document/documentService";
import { Document, Folder } from "@/types/document.types";
import { DocumentGrid } from "@/features/documents/components/user/DocumentGrid";
import { DocumentList } from "@/features/documents/components/user/DocumentList";
import { DocumentSearch } from "@/features/documents/components/user/DocumentSearch";
import {
  DocumentFilter,
  Filters,
} from "@/features/documents/components/user/DocumentFilter";
import { Pagination } from "@/components/common/Pagination/Pagination";
import { useDebounce } from "@/hooks/common/useDebounce";
import Button from "@/components/common/Button";
import { DocumentUploadModal } from "@/features/documents/components/user/DocumentUploadModal";
import { DocumentViewer } from "@/features/documents/components/user/DocumentViewer";
import { FolderManager } from "@/features/documents/components/user/FolderManager";

type ViewMode = "grid" | "list";
type SortOption =
  | "date_desc"
  | "date_asc"
  | "title_asc"
  | "size_asc"
  | "size_desc";

interface ExtendedFilters extends Filters {
  sortBy?: SortOption;
  dateRange?: "all" | "today" | "week" | "month" | "3months";
  status?: string;
}

const DOCUMENTS_PER_PAGE = 10;

const DocumentsPage: React.FC = () => {
  const navigate = useNavigate();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [filteredDocuments, setFilteredDocuments] = useState<Document[]>([]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<
    string | number | null
  >(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isUploadModalOpen, setIsUploadModalOpen] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState(0);
  const [searchQuery, setSearchQuery] = useState("");
  const debouncedSearchQuery = useDebounce(searchQuery, 500);
  const [filters, setFilters] = useState<ExtendedFilters>({
    sortBy: "date_desc",
  });
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [previewDoc, setPreviewDoc] = useState<Document | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPreviewDoc(null);
    };
    if (previewDoc) window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [previewDoc]);

  // Fetch folders
  const fetchFolders = useCallback(async () => {
    try {
      const foldersList = await documentService.getFolders();
      setFolders(foldersList);
    } catch (err) {
      console.error("Failed to fetch folders:", err);
      setError("Không thể tải thư mục. Vui lòng thử lại sau.");
    }
  }, []);

  // Fetch documents
  const fetchDocuments = useCallback(async () => {
    setIsLoading(true);
    try {
      const response = await documentService.getDocuments({
        page: currentPage,
        limit: DOCUMENTS_PER_PAGE,
        query: debouncedSearchQuery,
        folderId: selectedFolderId || undefined,
      });
      setDocuments(response.data);
      setTotalPages(Math.ceil(response.total / DOCUMENTS_PER_PAGE));
      setError(null);
    } catch (err: any) {
      console.error("❌ Fetch documents error:", err);
      if (err?.status === 401) {
        localStorage.removeItem("auth_token");
        sessionStorage.removeItem("auth_token");
        navigate("/login", { replace: true });
        return;
      }
      setError("Không thể tải tài liệu. Vui lòng thử lại sau.");
    } finally {
      setIsLoading(false);
    }
  }, [currentPage, debouncedSearchQuery, selectedFolderId, navigate]);

  // Apply filters
  useEffect(() => {
    let result = [...documents];

    if (filters.type) {
      const filterType = filters.type.toLowerCase();
      result = result.filter(
        (doc) => (doc.type?.toLowerCase() || "") === filterType
      );
    }

    if (filters.status) {
      result = result.filter((doc) => doc.status === filters.status);
    }

    if (filters.dateRange && filters.dateRange !== "all") {
      const now = new Date();
      let daysAgo = 0;

      switch (filters.dateRange) {
        case "today":
          daysAgo = 0;
          break;
        case "week":
          daysAgo = 7;
          break;
        case "month":
          daysAgo = 30;
          break;
        case "3months":
          daysAgo = 90;
          break;
      }

      const cutoffDate = new Date(
        now.getTime() - daysAgo * 24 * 60 * 60 * 1000
      );

      result = result.filter((doc) => new Date(doc.uploadDate) >= cutoffDate);
    }

    switch (filters.sortBy) {
      case "date_desc":
        result.sort(
          (a, b) =>
            new Date(b.uploadDate).getTime() - new Date(a.uploadDate).getTime()
        );
        break;
      case "date_asc":
        result.sort(
          (a, b) =>
            new Date(a.uploadDate).getTime() - new Date(b.uploadDate).getTime()
        );
        break;
      case "title_asc":
        result.sort((a, b) => a.title.localeCompare(b.title));
        break;
      case "size_asc":
        result.sort((a, b) => a.fileSize - b.fileSize);
        break;
      case "size_desc":
        result.sort((a, b) => b.fileSize - a.fileSize);
        break;
    }

    setFilteredDocuments(result);
  }, [documents, filters]);

  useEffect(() => {
    fetchFolders();
  }, [fetchFolders]);
  useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments]);

  const handleSearch = (query: string) => {
    setSearchQuery(query);
    setCurrentPage(1);
  };
  const handleFilterChange = (newFilters: Partial<ExtendedFilters>) => {
    setFilters((prev) => ({ ...prev, ...newFilters }));
    setCurrentPage(1);
  };
  const handleViewDocument = (id: string) => {
    navigate(`/user/documents/${id}`);
  };

  const handleStartEdit = (doc: Document) => {
    setEditingId(String(doc.id));
    setEditingTitle(doc.title || "");
  };
  const handleSaveEdit = async (id: string) => {
    if (!editingTitle.trim()) return setEditingId(null);
    try {
      await documentService.renameDocument(id, editingTitle);
      setDocuments((prev) =>
        prev.map((doc) =>
          String(doc.id) === id ? { ...doc, title: editingTitle } : doc
        )
      );
      setEditingId(null);
    } catch (err) {
      console.error("Failed to update document:", err);
      setError("Cập nhật tên tài liệu thất bại.");
    }
  };
  const handleCancelEdit = () => {
    setEditingId(null);
    setEditingTitle("");
  };

  const handleDeleteDocument = async (id: string) => {
    if (!window.confirm("Bạn có chắc chắn muốn xóa tài liệu này không?"))
      return;
    try {
      await documentService.deleteDocument(id);
      setDocuments((prev) => prev.filter((doc) => String(doc.id) !== id));
    } catch (err) {
      console.error("Failed to delete document:", err);
      setError("Xóa tài liệu thất bại.");
    }
  };

  // Folder handlers
  const handleSelectFolder = (folderId: string | number | null) => {
    setSelectedFolderId(folderId);
    setCurrentPage(1);
  };

  const handleCreateFolder = async (name: string, description?: string) => {
    try {
      const newFolder = await documentService.createFolder(name, description);
      setFolders((prev) => [...prev, newFolder]);
    } catch (err) {
      console.error("Failed to create folder:", err);
      setError("Tạo thư mục thất bại.");
    }
  };

  const handleDeleteFolder = async (folderId: string | number) => {
    try {
      await documentService.deleteFolder(folderId);
      setFolders((prev) => prev.filter((folder) => folder.id !== folderId));
      if (selectedFolderId === folderId) setSelectedFolderId(null);
    } catch (err) {
      console.error("Failed to delete folder:", err);
      setError("Xóa thư mục thất bại.");
    }
  };

  const handleRenameFolder = async (
    folderId: string | number,
    newName: string
  ) => {
    try {
      await documentService.renameFolder(folderId, newName);
      setFolders((prev) =>
        prev.map((folder) =>
          folder.id === folderId ? { ...folder, name: newName } : folder
        )
      );
    } catch (err) {
      console.error("Failed to rename folder:", err);
      setError("Đổi tên thư mục thất bại.");
    }
  };

  const handleUploadSuccess = (newDoc: Document) => {
    setIsUploadModalOpen(false);
    setDocuments((prev) => [newDoc, ...prev]);
    setTotalPages(Math.ceil((documents.length + 1) / DOCUMENTS_PER_PAGE));
  };

  return (
    <div className="relative min-h-full p-2 pb-28 bg-transparent md:p-4 lg:p-6 animate-fade-in">
      {/* Header */}
      <div className="relative p-8 mb-8 overflow-hidden border border-white/[0.08] rounded-3xl bg-[#111117]/80 backdrop-blur-xl md:p-10">
        <div className="relative z-10 flex flex-col items-start justify-between gap-6 md:flex-row md:items-center">
          <div>
            <h1 className="flex items-center gap-4 mb-3 text-3xl font-bold text-zinc-100 md:text-4xl tracking-tight">
              <FiEdit2 className="w-7 h-7 text-indigo-400" /> Thư viện tài liệu
            </h1>
            <p className="max-w-2xl text-[15px] font-normal text-zinc-400">
              Quản lý và tìm kiếm tài liệu của bạn một cách dễ dàng trong không gian làm việc tập trung.
            </p>
          </div>
          <div className="flex items-center gap-4">
            <Button
              onClick={() => setIsUploadModalOpen(true)}
              className="bg-indigo-500 hover:bg-indigo-400 text-white px-6 h-11 rounded-xl font-semibold shadow-lg shadow-indigo-500/20 transition-all duration-200 active:scale-95"
            >
              + Tải lên tài liệu
            </Button>
            <div className="flex items-center p-1 border border-white/10 bg-[#16161f] rounded-xl">
              <button
                onClick={() => setViewMode("grid")}
                className={`p-2.5 rounded-lg transition-all duration-200 ${
                  viewMode === "grid"
                    ? "bg-zinc-800 text-zinc-100 shadow-sm"
                    : "text-zinc-400 hover:text-zinc-100"
                }`}
              >
                <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 20 20">
                  <path d="M5 3a2 2 0 00-2 2v2a2 2 0 002 2h2a2 2 0 002-2V5a2 2 0 00-2-2H5zM5 11a2 2 0 00-2 2v2a2 2 0 002 2h2a2 2 0 002-2v-2a2 2 0 00-2-2H5zM11 5a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V5zM11 13a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z" />
                </svg>
              </button>
              <div className="w-px h-5 mx-1 bg-white/10"></div>
              <button
                onClick={() => setViewMode("list")}
                className={`p-2.5 rounded-lg transition-all duration-200 ${
                  viewMode === "list"
                    ? "bg-zinc-800 text-zinc-100 shadow-sm"
                    : "text-zinc-400 hover:text-zinc-100"
                }`}
              >
                <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 20 20">
                  <path fillRule="evenodd" d="M3 4a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zm0 4a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zm0 4a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zm0 4a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1z" clipRule="evenodd" />
                </svg>
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Folder Manager */}
      <div className="mb-8 p-6 apple-glass-heavy border border-white/5 rounded-3xl animate-in slide-in-from-top-4 duration-500">
        <FolderManager
          folders={folders}
          selectedFolderId={selectedFolderId}
          onSelectFolder={handleSelectFolder}
          onCreateFolder={handleCreateFolder}
          onDeleteFolder={handleDeleteFolder}
          onRenameFolder={handleRenameFolder}
        />
      </div>

      {/* Search & Filter */}
      <div className="relative z-30 mb-10">
        <div className="p-6 apple-glass border border-white/5 rounded-3xl space-y-6">
          <div className="w-full">
            <DocumentSearch onSearch={handleSearch} />
          </div>
          <div className="h-px bg-white/5"></div>
          <div className="w-full">
            <DocumentFilter onFilterChange={handleFilterChange} />
          </div>
        </div>
      </div>

      {/* Documents */}
      <div className="relative z-10 animate-fade-in">
        {isLoading ? (
          <div className="flex flex-col items-center justify-center h-64 border bg-accent/40 backdrop-blur-sm rounded-xl border-primary/20">
            <div className="w-8 h-8 border-2 rounded-full animate-spin border-primary border-t-secondary"></div>
          </div>
        ) : error ? (
          <div className="p-6 text-center border bg-red-500/10 border-red-500/30 rounded-xl">
            <div className="flex items-center justify-center gap-2 mb-2">
              <FiX className="w-5 h-5 text-red-400" />
              <p className="text-red-400">{error}</p>
            </div>
          </div>
        ) : filteredDocuments.length === 0 ? (
          <div className="p-12 text-center border bg-accent/40 backdrop-blur-sm border-primary/20 rounded-xl">
            <p className="text-text-muted">Không tìm thấy tài liệu</p>
          </div>
        ) : (
          <>
            {viewMode === "grid" ? (
              <DocumentGrid
                documents={filteredDocuments}
                onDelete={handleDeleteDocument}
                editingId={editingId}
                editingTitle={editingTitle}
                onStartEdit={handleStartEdit}
                onSaveEdit={handleSaveEdit}
                onCancelEdit={handleCancelEdit}
                onEditingTitleChange={setEditingTitle}
                onView={handleViewDocument}
                onPreview={setPreviewDoc}
              />
            ) : (
              <DocumentList
                documents={filteredDocuments}
                onDelete={handleDeleteDocument}
                editingId={editingId}
                editingTitle={editingTitle}
                onStartEdit={handleStartEdit}
                onSaveEdit={handleSaveEdit}
                onCancelEdit={handleCancelEdit}
                onEditingTitleChange={setEditingTitle}
                onView={handleViewDocument}
                onPreview={setPreviewDoc}
              />
            )}
            <div className="mt-8">
              <Pagination
                currentPage={currentPage}
                totalPages={totalPages}
                onPageChange={setCurrentPage}
              />
            </div>
          </>
        )}
      </div>

      {/* Interactive File Content Preview Modal */}
      {previewDoc && (
        <div
          onClick={() => setPreviewDoc(null)}
          className="fixed inset-0 z-50 flex items-center justify-center p-4 md:p-8 bg-black/75 backdrop-blur-md animate-fade-in"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-5xl bg-[#101016] border border-white/10 rounded-3xl shadow-2xl overflow-hidden flex flex-col"
          >
            {/* Modal Header */}
            <div className="flex items-center justify-between gap-4 px-6 py-4 bg-[#14141c] border-b border-white/[0.08]">
              <div className="min-w-0">
                <div className="flex items-center gap-2.5">
                  <span className="px-2 py-0.5 text-[10px] font-bold uppercase rounded-md bg-indigo-500/15 text-indigo-300 border border-indigo-500/25">
                    {previewDoc.type}
                  </span>
                  <h3 className="text-base md:text-lg font-bold text-zinc-100 truncate">
                    {previewDoc.title}
                  </h3>
                </div>
              </div>
              <div className="flex items-center gap-2 flex-shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    const id = String(previewDoc.id);
                    setPreviewDoc(null);
                    handleViewDocument(id);
                  }}
                  className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-zinc-200 bg-white/[0.06] hover:bg-white/10 border border-white/10 rounded-xl transition-all"
                >
                  <FiExternalLink className="w-3.5 h-3.5 text-indigo-400" />
                  <span>Mở chi tiết</span>
                </button>
                <button
                  type="button"
                  onClick={() => setPreviewDoc(null)}
                  className="p-2 text-zinc-400 hover:text-white hover:bg-white/[0.08] rounded-xl transition-all"
                  title="Đóng (Esc)"
                >
                  <FiX className="w-5 h-5" />
                </button>
              </div>
            </div>

            {/* Embedded Universal Viewer */}
            <div className="p-3 md:p-4 bg-[#09090b]">
              <DocumentViewer document={previewDoc} heightClass="h-[72vh]" />
            </div>
          </div>
        </div>
      )}

      {/* Upload Modal */}
      <DocumentUploadModal
        isOpen={isUploadModalOpen}
        onClose={() => setIsUploadModalOpen(false)}
        onUploadSuccess={handleUploadSuccess}
      />
    </div>
  );
};

export default DocumentsPage;
