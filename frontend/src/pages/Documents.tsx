import { Pager } from '../components/common/Pager';
import { PAGE_SIZE } from '../services/pagination';
import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';

import { MarkdownRenderer } from '../components/common/MarkdownRenderer';
import { useDocumentStore } from '../store/documentStore';
import { useChatStore } from '../store/chatStore';
import { useAuthStore } from '../store/authStore';
import { documentService, DocumentSummary } from '../services/documents';
import {
  downloadMarkdownFile,
  exportMarkdownAsPdf,
  formatSummaryMarkdown,
} from '../utils/export';
import {
  FileText,
  Search,
  Trash2,
  RefreshCw,
  MessageSquare,
  HardDrive,
  Layers,
  CheckCircle2,
  AlertCircle,
  Plus,
  X,
  Sparkles,
  Copy,
  Check,
  Download,
  Link2,
  Folder,
  FolderPlus,
  ArrowLeft,
} from 'lucide-react';

export const Documents: React.FC = () => {
  const navigate = useNavigate();
  const {
    documents,
    offset,
    total,
    stats,
    isLoading,
    isUploading,
    error,
    clearError,
    fetchDocuments,
    fetchStats,
    uploadDocument,
    ingestUrl,
    updateDocumentFolder,
    deleteDocument,
    reindexDocument,
  } = useDocumentStore();

  const { user } = useAuthStore();
  const { setSelectedDocumentId, setSelectedFolder, startNewChat } = useChatStore();

  const customFolderKey = user?.id ? `custom_folders_${user.id}` : null;
  const loadedFolderKeyRef = useRef<string | null>(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [activeFolder, setActiveFolder] = useState<string | null>(null);
  const [customFolders, setCustomFolders] = useState<string[]>([]);
  const [showNewFolderForm, setShowNewFolderForm] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [viewAllFiles, setViewAllFiles] = useState(false);
  const [moveDoc, setMoveDoc] = useState<{ id: number; filename: string; folder?: string | null } | null>(null);
  const [moveFolderDraft, setMoveFolderDraft] = useState('');
  const [deleteConfirmId, setDeleteConfirmId] = useState<number | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  // Search locally for a single page and query the server for larger libraries.
  const serverSearch = useRef(false);
  const query = searchTerm.trim().toLowerCase();
  const folderCounts = documents.reduce<Record<string, number>>((acc, doc) => {
    if (doc.folder) {
      acc[doc.folder] = (acc[doc.folder] || 0) + 1;
    }
    return acc;
  }, {});
  const availableFolders = Array.from(
    new Set([
      ...Object.keys(folderCounts),
      ...customFolders,
    ])
  ).sort((a, b) => a.localeCompare(b));

  const visibleDocuments = documents.filter((doc) => {
    const matchesSearch = doc.filename.toLowerCase().includes(query);
    if (!matchesSearch) return false;
    if (activeFolder !== null) return doc.folder === activeFolder;
    if (query || viewAllFiles) return true;
    return !doc.folder;
  });

  const summaryRequest = useRef(0);
  const [summaryData, setSummaryData] = useState<DocumentSummary | null>(null);
  const [summaryCache, setSummaryCache] = useState<Record<number, DocumentSummary>>({});
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [isGeneratingSummary, setIsGeneratingSummary] = useState(false);
  const [summaryDocId, setSummaryDocId] = useState<number | null>(null);
  const [summaryDocName, setSummaryDocName] = useState('');
  const [copiedSummary, setCopiedSummary] = useState(false);
  const [showUrlForm, setShowUrlForm] = useState(false);
  const [urlInput, setUrlInput] = useState('');

  useEffect(() => {
    fetchDocuments(undefined, 0, true);
    fetchStats();
  }, [fetchDocuments, fetchStats]);

  useEffect(() => {
    if (!customFolderKey) {
      loadedFolderKeyRef.current = null;
      setCustomFolders([]);
      return;
    }
    if (loadedFolderKeyRef.current !== customFolderKey) {
      loadedFolderKeyRef.current = customFolderKey;
      try {
        const raw = localStorage.getItem(customFolderKey);
        setCustomFolders(raw ? (JSON.parse(raw) as string[]) : []);
      } catch {
        setCustomFolders([]);
      }
      return;
    }
    try {
      localStorage.setItem(customFolderKey, JSON.stringify(customFolders));
    } catch {
      // Ignore storage quota issues
    }
  }, [customFolderKey, customFolders]);

  const handleSearch = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value;
    setSearchTerm(value);
    if (documents.length < total && (serverSearch.current || total > PAGE_SIZE || isLoading)) {
      serverSearch.current = Boolean(value.trim());
      void fetchDocuments(value.trim());
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const file = e.target.files[0];
      e.target.value = '';
      await uploadDocument(file, activeFolder);
    }
  };

  const handleUrlSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = urlInput.trim();
    if (!trimmed || isUploading) return;
    const doc = await ingestUrl(trimmed, activeFolder);
    if (doc) {
      setUrlInput('');
      setShowUrlForm(false);
    }
  };

  const handleCreateFolder = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = newFolderName.trim();
    if (!cleaned) return;
    setCustomFolders((prev) => (prev.includes(cleaned) ? prev : [...prev, cleaned]));
    setNewFolderName('');
    setShowNewFolderForm(false);
    setActiveFolder(cleaned);
  };

  const handleMoveDocument = async (targetFolder: string | null) => {
    if (!moveDoc) return;
    const cleaned = targetFolder?.trim() || null;
    const docId = moveDoc.id;
    setMoveDoc(null);
    if (cleaned) {
      setCustomFolders((prev) => prev.filter((f) => f !== cleaned));
    }
    await updateDocumentFolder(docId, cleaned);
  };

  const handleAskInChat = (documentId: number) => {
    setSelectedDocumentId(documentId);
    startNewChat();
    navigate('/chat');
  };

  const handleGenerateSummary = async (docId: number, filename: string, forceRefresh = false) => {
    const request = ++summaryRequest.current;
    setCopiedSummary(false);
    setSummaryDocId(docId);
    setSummaryDocName(filename);
    setSummaryError(null);
    if (!forceRefresh && summaryCache[docId]) {
      setSummaryData(summaryCache[docId]);
      setIsGeneratingSummary(false);
      return;
    }

    setIsGeneratingSummary(true);
    setSummaryData(null);
    try {
      const res = await documentService.generateSummary(docId);
      if (request !== summaryRequest.current) return;
      setSummaryData(res);
      setSummaryCache((prev) => ({ ...prev, [docId]: res }));
    } catch (err: any) {
      if (request !== summaryRequest.current) return;
      setSummaryError(err.response?.data?.detail || 'Failed to generate document summary.');
    } finally {
      if (request === summaryRequest.current) setIsGeneratingSummary(false);
    }
  };

  const copySummary = () => {
    if (summaryData) {
      navigator.clipboard.writeText(summaryData.summary);
      setCopiedSummary(true);
      setTimeout(() => setCopiedSummary(false), 2000);
    }
  };

  const handleDeleteConfirm = async () => {
    if (!deleteConfirmId) return;
    setIsDeleting(true);
    try {
      const deleted = await deleteDocument(deleteConfirmId);
      if (deleted) {
        setSummaryCache((prev) => {
          const next = { ...prev };
          delete next[deleteConfirmId];
          return next;
        });
      }
    } finally {
      setIsDeleting(false);
      setDeleteConfirmId(null);
    }
  };

  const formatBytes = (bytes?: number) => {
    if (!bytes) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white tracking-tight flex items-center gap-2">
            <FileText className="w-6 h-6 text-indigo-600 dark:text-indigo-400" />
            Knowledge Base Documents
          </h1>
          <p className="text-slate-600 dark:text-slate-400 text-sm mt-0.5">
            Manage your knowledge base (PDF, DOCX, TXT, MD), generate AI executive summaries, or re-index files.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={isUploading}
            onClick={() => setShowUrlForm((prev) => !prev)}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-slate-100 dark:bg-white/5 hover:bg-slate-200 dark:hover:bg-white/10 border border-slate-200 dark:border-white/10 text-slate-700 dark:text-slate-200 font-medium text-xs transition-all disabled:opacity-50 shrink-0"
          >
            <Link2 className="w-4 h-4 text-cyan-600 dark:text-cyan-400" />
            <span>Add Web / YouTube URL</span>
          </button>

          <label className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-medium text-xs cursor-pointer shadow-lg shadow-indigo-600/25 transition-all glow-btn shrink-0">
            {isUploading ? (
              <span className="flex items-center gap-2">
                <span className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                Uploading & Indexing...
              </span>
            ) : (
              <>
                <Plus className="w-4 h-4" />
                <span>{activeFolder ? `Upload to "${activeFolder}"` : 'Upload Document'}</span>
              </>
            )}
            <input
              type="file"
              accept=".pdf,.docx,.txt,.md"
              disabled={isUploading}
              onChange={handleFileUpload}
              className="hidden"
            />
          </label>
        </div>
      </div>

      {showUrlForm && (
        <form
          onSubmit={handleUrlSubmit}
          className="glass-panel p-4 rounded-2xl border border-cyan-500/30 flex flex-col sm:flex-row items-stretch sm:items-center gap-3"
        >
          <div className="flex items-center gap-2 flex-1">
            <Link2 className="w-4 h-4 text-cyan-600 dark:text-cyan-400 shrink-0" />
            <input
              type="url"
              required
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="Paste a webpage or YouTube URL (e.g. https://en.wikipedia.org/... or https://youtu.be/...)"
              className="w-full bg-transparent text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 text-xs focus:outline-none"
            />
          </div>
          <div className="flex items-center gap-2 justify-end">
            <button
              type="button"
              onClick={() => {
                setShowUrlForm(false);
                setUrlInput('');
              }}
              className="px-3 py-2 rounded-xl text-xs text-slate-500 hover:text-slate-900 dark:hover:text-white"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isUploading || !urlInput.trim()}
              className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-medium disabled:opacity-50 transition-colors"
            >
              {isUploading ? 'Fetching...' : 'Ingest URL'}
            </button>
          </div>
        </form>
      )}

      {/* Error Alert */}
      {error && (
        <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-xs flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
          <button onClick={() => { fetchDocuments(searchTerm.trim() || undefined, 0, true); fetchStats(); }}>
            Refresh
          </button>
          <button onClick={clearError} className="p-1 hover:text-slate-900 dark:hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Stats overview */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="glass-panel p-4 rounded-xl border border-slate-200 dark:border-white/10 flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-indigo-50 dark:bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 flex items-center justify-center shrink-0">
            <FileText className="w-5 h-5" />
          </div>
          <div>
            <p className="text-slate-500 dark:text-slate-400 text-xs uppercase font-medium">Total Files</p>
            <p className="text-lg font-bold text-slate-900 dark:text-white">{stats?.total_documents ?? documents.length}</p>
          </div>
        </div>

        <div className="glass-panel p-4 rounded-xl border border-slate-200 dark:border-white/10 flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-purple-50 dark:bg-purple-500/10 text-purple-600 dark:text-purple-400 flex items-center justify-center shrink-0">
            <Layers className="w-5 h-5" />
          </div>
          <div>
            <p className="text-slate-500 dark:text-slate-400 text-xs uppercase font-medium">Indexed Pages</p>
            <p className="text-lg font-bold text-slate-900 dark:text-white">{stats?.total_pages || 0}</p>
          </div>
        </div>

        <div className="glass-panel p-4 rounded-xl border border-slate-200 dark:border-white/10 flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-amber-50 dark:bg-amber-500/10 text-amber-600 dark:text-amber-400 flex items-center justify-center shrink-0">
            <HardDrive className="w-5 h-5" />
          </div>
          <div>
            <p className="text-slate-500 dark:text-slate-400 text-xs uppercase font-medium">Storage Size</p>
            <p className="text-lg font-bold text-slate-900 dark:text-white">{formatBytes(stats?.total_file_size_bytes)}</p>
          </div>
        </div>
      </div>

      {/* Search Bar */}
      <div className="glass-panel p-4 rounded-2xl border border-slate-200 dark:border-white/10 flex items-center gap-3">
        <Search className="w-4 h-4 text-slate-400 shrink-0" />
        <input
          type="text"
          value={searchTerm}
          aria-label="Search documents"
          onChange={handleSearch}
          placeholder={
            activeFolder
              ? `Search inside "${activeFolder}"...`
              : 'Search documents across all folders...'
          }
          className="w-full bg-transparent text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 text-sm focus:outline-none"
        />
      </div>

      {/* Folder Breadcrumb (Inside Folder) OR Google Drive Folder Cards (Root) */}
      {activeFolder !== null ? (
        <div className="glass-panel p-4 rounded-2xl border border-indigo-200 dark:border-indigo-500/30 bg-indigo-50/50 dark:bg-indigo-500/5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setActiveFolder(null)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-white/10 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>All Folders</span>
            </button>
            <div className="flex items-center gap-2">
              <Folder className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-base font-bold text-slate-900 dark:text-white">{activeFolder}</h2>
              <span className="text-xs text-slate-500 dark:text-slate-400">
                ({folderCounts[activeFolder] || 0} {(folderCounts[activeFolder] || 0) === 1 ? 'file' : 'files'})
              </span>
            </div>
          </div>

          <button
            type="button"
            disabled={(folderCounts[activeFolder] || 0) === 0}
            onClick={() => {
              startNewChat();
              setSelectedFolder(activeFolder);
              navigate('/chat');
            }}
            className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium flex items-center gap-2 shadow-md shadow-indigo-600/20 transition-colors disabled:opacity-40"
          >
            <MessageSquare className="w-3.5 h-3.5" />
            <span>Chat with "{activeFolder}"</span>
          </button>
        </div>
      ) : !query && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
              <Folder className="w-3.5 h-3.5 text-indigo-500" />
              Folders ({availableFolders.length})
            </h2>
            <div className="flex items-center gap-2">
              {Object.keys(folderCounts).length > 0 && (
                <button
                  type="button"
                  onClick={() => setViewAllFiles((prev) => !prev)}
                  className="px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-white/5 hover:bg-slate-200 dark:hover:bg-white/10 text-xs font-medium text-slate-600 dark:text-slate-300 transition-colors"
                >
                  {viewAllFiles ? 'Show Unfiled Only' : `Show All Files (${documents.length})`}
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowNewFolderForm((prev) => !prev)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-50 dark:bg-indigo-500/10 hover:bg-indigo-100 dark:hover:bg-indigo-500/20 border border-indigo-200 dark:border-indigo-500/20 text-indigo-700 dark:text-indigo-300 text-xs font-medium transition-colors"
              >
                <FolderPlus className="w-3.5 h-3.5" />
                <span>New Folder</span>
              </button>
            </div>
          </div>

          {showNewFolderForm && (
            <form
              onSubmit={handleCreateFolder}
              className="glass-panel p-3 rounded-2xl border border-indigo-500/30 flex items-center gap-2"
            >
              <Folder className="w-4 h-4 text-indigo-500 shrink-0" />
              <input
                type="text"
                required
                maxLength={60}
                autoFocus
                value={newFolderName}
                onChange={(e) => setNewFolderName(e.target.value)}
                placeholder="Enter folder / topic name (e.g. Biology, Work, Tax 2026)..."
                className="w-full bg-transparent text-xs text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none"
              />
              <button
                type="button"
                onClick={() => {
                  setShowNewFolderForm(false);
                  setNewFolderName('');
                }}
                className="px-2.5 py-1.5 text-xs text-slate-500 hover:text-slate-900 dark:hover:text-white"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-3.5 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium"
              >
                Create
              </button>
            </form>
          )}

          {availableFolders.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
              {availableFolders.map((folderName) => {
                const count = folderCounts[folderName] || 0;
                return (
                  <div
                    key={folderName}
                    onClick={() => setActiveFolder(folderName)}
                    className="glass-panel p-4 rounded-2xl border border-slate-200 dark:border-white/10 hover:border-indigo-400 dark:hover:border-indigo-500/40 hover:bg-indigo-50/40 dark:hover:bg-white/5 cursor-pointer transition-all flex items-center justify-between gap-2 group"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-10 h-10 rounded-xl bg-indigo-100 dark:bg-indigo-500/20 text-indigo-600 dark:text-indigo-300 flex items-center justify-center shrink-0">
                        <Folder className="w-5 h-5" />
                      </div>
                      <div className="min-w-0">
                        <p className="font-semibold text-sm text-slate-900 dark:text-white truncate">
                          {folderName}
                        </p>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          {count} {count === 1 ? 'file' : 'files'}
                        </p>
                      </div>
                    </div>
                    {count > 0 ? (
                      <button
                        type="button"
                        title={`Chat with "${folderName}"`}
                        onClick={(e) => {
                          e.stopPropagation();
                          startNewChat();
                          setSelectedFolder(folderName);
                          navigate('/chat');
                        }}
                        className="p-2 rounded-xl bg-indigo-50 dark:bg-indigo-500/15 text-indigo-600 dark:text-indigo-300 opacity-0 group-hover:opacity-100 hover:bg-indigo-100 dark:hover:bg-indigo-500/30 transition-all shrink-0"
                      >
                        <MessageSquare className="w-3.5 h-3.5" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        title={`Remove empty folder "${folderName}"`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setCustomFolders((prev) => prev.filter((f) => f !== folderName));
                          if (activeFolder === folderName) setActiveFolder(null);
                        }}
                        className="p-2 rounded-xl bg-slate-100 dark:bg-white/5 text-slate-400 hover:text-red-500 dark:hover:text-red-400 opacity-0 group-hover:opacity-100 transition-all shrink-0"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Document Table */}
      <div className="glass-panel rounded-2xl border border-slate-200 dark:border-white/10 overflow-hidden">
        {isLoading ? (
          <div className="p-12 text-center text-slate-500 dark:text-slate-400 text-sm flex items-center justify-center gap-2">
            <span className="w-4 h-4 border-2 border-indigo-500 dark:border-indigo-400 border-t-transparent rounded-full animate-spin" />
            Loading documents...
          </div>
        ) : visibleDocuments.length === 0 ? (
          <div className="p-12 text-center text-slate-500 dark:text-slate-400 space-y-3">
            <FileText className="w-10 h-10 mx-auto text-slate-400 dark:text-slate-600" />
            <p className="text-sm">
              {query
                ? 'No matching documents found.'
                : activeFolder
                  ? `Folder "${activeFolder}" is empty.`
                  : documents.length > 0
                    ? 'All documents are organized inside your folders above.'
                    : 'No documents found in your knowledge base.'}
            </p>
            <p className="text-xs text-slate-500">
              {activeFolder
                ? `Upload a file or add a URL above to store it directly inside "${activeFolder}".`
                : documents.length > 0 && !query
                  ? 'Click any folder card above to view its files, or click "Show All Files".'
                  : 'Upload a PDF, Word (.docx), TXT, or Markdown file to get started.'}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100/90 dark:bg-slate-900/80 text-slate-600 dark:text-slate-400 font-semibold uppercase tracking-wider border-b border-slate-200 dark:border-white/10">
                <tr>
                  <th className="p-4">Filename</th>
                  <th className="p-4">Page Count</th>
                  <th className="p-4">Size</th>
                  <th className="p-4">Status</th>
                  <th className="p-4">Uploaded Date</th>
                  <th className="p-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-white/5 text-slate-700 dark:text-slate-300">
                {visibleDocuments.map((doc) => (
                  <tr key={doc.id} className="hover:bg-slate-50 dark:hover:bg-white/5 transition-colors">
                    <td className="p-4 font-medium text-slate-900 dark:text-white">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-lg bg-indigo-100 dark:bg-indigo-600/20 text-indigo-600 dark:text-indigo-300 flex items-center justify-center shrink-0">
                          <FileText className="w-4 h-4" />
                        </div>
                        <div className="min-w-0">
                          <p className="truncate max-w-xs">{doc.filename}</p>
                          {(query || viewAllFiles) && doc.folder && (
                            <p className="text-[10px] text-indigo-500 dark:text-indigo-400 flex items-center gap-1 mt-0.5">
                              <Folder className="w-2.5 h-2.5" /> {doc.folder}
                            </p>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="p-4">{doc.page_count} pages</td>
                    <td className="p-4">{formatBytes(doc.file_size)}</td>
                    <td className="p-4">
                      <span
                        className={`font-semibold px-2.5 py-1 rounded-full text-[10px] border flex items-center gap-1 w-max ${
                          doc.status === 'indexed'
                            ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20'
                            : doc.status === 'processing'
                            ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20'
                            : 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/20'
                        }`}
                      >
                        {doc.status === 'indexed' ? (
                          <CheckCircle2 className="w-3 h-3" />
                        ) : (
                          <AlertCircle className="w-3 h-3" />
                        )}
                        {doc.status === 'deleting' ? 'Retry deletion' : doc.status}
                      </span>
                    </td>
                    <td className="p-4 text-slate-500 dark:text-slate-400">
                      {new Date(doc.uploaded_at).toLocaleDateString()}
                    </td>
                    <td className="p-4 text-right">
                      <div className="flex items-center justify-end gap-2">
                        {doc.status === 'deleting' ? (
                          <span>Retry deletion</span>
                        ) : (
                          <>
                          <button
                            onClick={() => handleGenerateSummary(doc.id, doc.filename)}
                            title="Generate AI Executive Summary"
                            className="px-2.5 py-1 rounded-lg bg-gradient-to-r from-purple-600 to-indigo-600 text-white font-medium text-[11px] flex items-center gap-1.5 shadow hover:from-purple-500 hover:to-indigo-500 transition-all"
                          >
                            <Sparkles className="w-3 h-3" />
                            <span>AI Summary</span>
                          </button>

                          <button
                            onClick={() => handleAskInChat(doc.id)}
                            title="Ask in Chat"
                            className="p-1.5 rounded-lg bg-indigo-100 dark:bg-indigo-600/20 text-indigo-600 dark:text-indigo-300 hover:bg-indigo-200 dark:hover:bg-indigo-600/40 transition-colors"
                          >
                            <MessageSquare className="w-3.5 h-3.5" />
                          </button>

                          <button
                            onClick={() => {
                              setMoveDoc({ id: doc.id, filename: doc.filename, folder: doc.folder });
                              setMoveFolderDraft(doc.folder || '');
                            }}
                            title="Move to folder"
                            className="p-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 hover:text-indigo-600 dark:hover:text-indigo-300 transition-colors"
                          >
                            <Folder className="w-3.5 h-3.5" />
                          </button>

                          <button
                            onClick={() => {
                              setSummaryCache((prev) => {
                                if (!prev[doc.id]) return prev;
                                const next = { ...prev };
                                delete next[doc.id];
                                return next;
                              });
                              reindexDocument(doc.id);
                            }}
                            title="Re-index into ChromaDB"
                            className="p-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white transition-colors"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                          </button>

                          </>
                        )}
                        <button
                          onClick={() => setDeleteConfirmId(doc.id)}
                          title="Delete document"
                          className="p-1.5 rounded-lg bg-red-500/10 text-red-600 dark:text-red-400 hover:bg-red-500/20 transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {documents.length < total && (
        <Pager offset={offset} total={total} loading={isLoading}
          move={(next) => fetchDocuments(searchTerm.trim(), next)} />
      )}

      {/* Move Document to Folder Modal */}
      {moveDoc && (
        <div className="fixed inset-0 z-50 bg-black/50 dark:bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-panel w-full max-w-md rounded-2xl p-6 border border-slate-200 dark:border-white/10 shadow-2xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Folder className="w-4 h-4 text-indigo-500" />
                Move to Folder
              </h3>
              <button
                type="button"
                onClick={() => setMoveDoc(null)}
                className="p-1 text-slate-400 hover:text-slate-900 dark:hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
              File: <span className="font-medium text-slate-800 dark:text-slate-200">{moveDoc.filename}</span>
            </p>

            {availableFolders.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Existing Folders
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {availableFolders.map((folderName) => (
                    <button
                      key={folderName}
                      type="button"
                      onClick={() => void handleMoveDocument(folderName)}
                      className={`px-2.5 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 border transition-colors ${
                        moveDoc.folder === folderName
                          ? 'bg-indigo-600 text-white border-indigo-600'
                          : 'bg-slate-100 dark:bg-white/5 hover:bg-indigo-50 dark:hover:bg-indigo-500/15 text-slate-700 dark:text-slate-200 border-slate-200 dark:border-white/10'
                      }`}
                    >
                      <Folder className="w-3 h-3" />
                      <span>{folderName}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void handleMoveDocument(moveFolderDraft);
              }}
              className="space-y-3 pt-1"
            >
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
                  Or Create New Folder
                </label>
                <input
                  type="text"
                  maxLength={60}
                  value={moveFolderDraft}
                  onChange={(e) => setMoveFolderDraft(e.target.value)}
                  placeholder="Type folder name..."
                  className="w-full px-3 py-2 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-white/10 text-xs text-slate-900 dark:text-white focus:outline-none focus:border-indigo-500"
                />
              </div>

              <div className="flex items-center justify-between gap-2 pt-2">
                {moveDoc.folder ? (
                  <button
                    type="button"
                    onClick={() => void handleMoveDocument(null)}
                    className="px-3 py-2 rounded-xl bg-red-500/10 hover:bg-red-500/20 text-red-600 dark:text-red-400 text-xs font-medium"
                  >
                    Remove from Folder
                  </button>
                ) : (
                  <span />
                )}

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setMoveDoc(null)}
                    className="px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-xs text-slate-700 dark:text-slate-300"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={!moveFolderDraft.trim()}
                    className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium disabled:opacity-40"
                  >
                    Save
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteConfirmId && (
        <div className="fixed inset-0 z-50 bg-black/50 dark:bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-panel w-full max-w-md rounded-2xl p-6 border border-slate-200 dark:border-white/10 shadow-2xl space-y-4">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Delete Document</h3>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Are you sure you want to delete this document? This will remove the file from storage and purge all associated vector embeddings from ChromaDB.
            </p>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                onClick={() => setDeleteConfirmId(null)}
                disabled={isDeleting}
                className="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-xs font-medium hover:bg-slate-200 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                onClick={handleDeleteConfirm}
                disabled={isDeleting}
                className="px-4 py-2 rounded-xl bg-red-600 text-white text-xs font-medium hover:bg-red-500 disabled:opacity-50 flex items-center gap-2"
              >
                {isDeleting ? (
                  <>
                    <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    <span>Deleting...</span>
                  </>
                ) : (
                  <span>Delete Document</span>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* AI Summary Modal */}
      {(isGeneratingSummary || summaryData || summaryError) && (
        <div className="fixed inset-0 z-50 bg-black/60 dark:bg-black/70 backdrop-blur-md flex items-center justify-center p-4">
          <div className="glass-panel w-full max-w-2xl rounded-2xl p-6 border border-slate-200 dark:border-white/10 shadow-2xl space-y-4 max-h-[85vh] flex flex-col relative">
            <div className="flex items-center justify-between pb-3 border-b border-slate-200 dark:border-white/10">
              <div className="flex items-center gap-2 text-purple-600 dark:text-purple-400">
                <Sparkles className="w-5 h-5" />
                <h3 className="font-bold text-slate-900 dark:text-white text-base truncate">
                  AI Summary: {summaryDocName}
                </h3>
              </div>
              <button
                aria-label="Close summary"
                onClick={() => {
                  summaryRequest.current++;
                  setSummaryData(null);
                  setSummaryError(null);
                  setSummaryDocId(null);
                  setIsGeneratingSummary(false);
                }}
                className="p-1 text-slate-400 hover:text-slate-900 dark:hover:text-white"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto pr-2 space-y-3">
              {isGeneratingSummary ? (
                <div className="p-12 text-center text-slate-500 dark:text-slate-400 space-y-3">
                  <span className="w-8 h-8 border-3 border-purple-500 border-t-transparent rounded-full animate-spin mx-auto block" />
                  <p className="text-sm font-medium text-slate-900 dark:text-white">Extracting details across all sections...</p>
                  <p className="text-xs text-slate-500">Large documents are read in multiple passes (this can take 5–12 seconds)...</p>
                </div>
              ) : summaryError ? (
                <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-xs flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{summaryError}</span>
                </div>
              ) : (
                <MarkdownRenderer content={summaryData?.summary || ''} />
              )}
            </div>

            {summaryData && (
              <div className="pt-3 border-t border-slate-200 dark:border-white/10 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <button
                    onClick={copySummary}
                    className="px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 text-xs font-medium flex items-center gap-1.5 transition-colors"
                  >
                    {copiedSummary ? <Check className="w-3.5 h-3.5 text-emerald-500 dark:text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                    <span>{copiedSummary ? 'Copied' : 'Copy'}</span>
                  </button>
                  <button
                    onClick={() =>
                      downloadMarkdownFile(
                        `${summaryData.filename}_summary`,
                        formatSummaryMarkdown(summaryData.filename, summaryData.summary)
                      )
                    }
                    className="px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 text-xs font-medium flex items-center gap-1.5 transition-colors"
                    title="Export summary as Markdown (.md)"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>.md</span>
                  </button>
                  <button
                    onClick={() => {
                      const md = formatSummaryMarkdown(summaryData.filename, summaryData.summary);
                      if (!exportMarkdownAsPdf(`Summary - ${summaryData.filename}`, md)) {
                        setSummaryError('Please allow pop-ups to export as PDF.');
                      }
                    }}
                    className="px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 text-xs font-medium flex items-center gap-1.5 transition-colors"
                    title="Export summary as PDF"
                  >
                    <FileText className="w-3.5 h-3.5" />
                    <span>.pdf</span>
                  </button>
                  {summaryDocId !== null && (
                    <button
                      onClick={() => void handleGenerateSummary(summaryDocId, summaryDocName, true)}
                      className="px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 text-xs font-medium flex items-center gap-1.5 transition-colors"
                      title="Regenerate fresh AI summary"
                    >
                      <RefreshCw className="w-3.5 h-3.5" />
                      <span>Regenerate</span>
                    </button>
                  )}
                </div>

                <button
                  onClick={() => {
                    handleAskInChat(summaryData.document_id);
                    setSummaryData(null);
                  }}
                  className="px-4 py-2 rounded-xl bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white text-xs font-medium flex items-center gap-2 shadow-lg shadow-indigo-600/30 transition-all glow-btn"
                >
                  <MessageSquare className="w-4 h-4" />
                  <span>Start Chatting about this Document</span>
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
