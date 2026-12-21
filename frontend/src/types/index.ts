export interface User {
  id: number;
  name: string;
  email: string;
  is_verified?: boolean;
  created_at: string;
}

export interface Document {
  id: number;
  filename: string;
  file_size: number;
  page_count: number;
  status: 'indexed' | 'processing' | 'failed' | 'deleting';
  folder?: string | null;
  uploaded_at: string;
}

export interface DocumentStats {
  total_documents: number;
  total_file_size_bytes: number;
  total_pages: number;
  indexed_count: number;
}

export interface CitationSource {
  document_id?: number | null;
  filename: string;
  page?: number;
  content: string;
}

export interface Message {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  sources?: CitationSource[];
  created_at: string;
}

export interface Conversation {
  id: number;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  last_message_preview?: string;
}

export interface ConversationDetail {
  scope_document_id?: number | null;
  scope_folder?: string | null;
  id: number;
  title: string;
  share_token?: string | null;
  created_at: string;
  updated_at: string;
  messages: Message[];
}

export interface SharedConversation {
  title: string;
  created_at: string;
  messages: (Omit<Message, 'sources'> & {
    sources?: { filename: string; page?: number | null }[] | null;
  })[];
}

export interface UserUsage {
  documents_used: number;
  documents_limit: number;
  storage_bytes_used: number;
  storage_bytes_limit: number;
  queries_today: number;
  queries_daily_limit: number;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}
