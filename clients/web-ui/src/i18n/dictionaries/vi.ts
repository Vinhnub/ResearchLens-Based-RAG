import type { TranslationDictionary } from "../types";

export const viDictionary: TranslationDictionary = {
  appTitle: "ResearchLens",
  appSubtitle: "Không gian Nghiên cứu RAG Đa ngôn ngữ",
  languageLabel: "Ngôn ngữ giao diện",
  nav: {
    workspace: "Không gian Tra cứu",
    knowledgeBases: "Kho Chủ đề (KB)",
    ingestionQueue: "Hàng đợi Xử lý PDF",
    adminConsole: "Quản trị Hệ thống",
  },
  roles: {
    system_admin: "Quản trị viên",
    lab_lead: "Trưởng nhóm",
    researcher: "Nghiên cứu viên",
  },
  kbPanel: {
    heading: "Cơ sở dữ liệu Chủ đề",
    createButton: "Tạo Chủ đề mới",
    emptyState: "Chưa có Cơ sở dữ liệu Chủ đề nào.",
    syncHealthy: "Đồng bộ 3 tầng (Raw / Meta / Vector)",
    reindexButton: "Lập chỉ mục lại",
    visibilityPrivate: "Cá nhân",
    visibilityShared: "Chia sẻ nhóm",
  },
  queryPanel: {
    placeholder: "Đặt câu hỏi nghiên cứu hoặc tìm đoạn trích bằng tiếng Việt hoặc tiếng Anh...",
    submitButton: "Truy vấn",
    modes: {
      extract: "Trích xuất nguyên văn",
      synthesize: "Tổng hợp trả lời",
      compare: "So sánh bài báo",
    },
    strategies: {
      hybrid: "Tìm kiếm Lai (Dense + Sparse RRF)",
      dense: "Ngữ nghĩa Dense",
      sparse: "Từ khóa Sparse / BM25",
    },
    filters: {
      yearFrom: "Từ năm",
      yearTo: "Đến năm",
      author: "Lọc tác giả",
      responseLang: "Ngôn ngữ trả lời",
    },
    citationsHeading: "Trích dẫn Xác thực",
    jumpToPage: "Mở trang PDF",
    noCitations: "Nhập truy vấn trên một hoặc nhiều Kho Chủ đề để xem trích dẫn theo từng trang.",
  },
  pdfViewer: {
    heading: "Trình xem PDF Gốc & Kiểm chứng Trích dẫn",
    pageIndicator: "Trang",
    rawPdfTab: "PDF Gốc",
    parsedMarkdownTab: "Markdown đã tách",
    highlightActive: "Đang đánh dấu vùng trích dẫn",
    emptyPrompt: "Chọn một thẻ trích dẫn ở cột bên trái để mở tài liệu gốc tại đúng số trang.",
  },
  errors: {
    unauthorized: "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.",
    forbidden: "Bạn không có quyền thực hiện thao tác này.",
    notFound: "Không tìm thấy Kho Chủ đề hoặc tài liệu được yêu cầu.",
    syncFailed: "Đồng bộ dữ liệu 3 tầng thất bại. Vui lòng kiểm tra log worker.",
    networkError: "Không thể kết nối tới API Gateway của ResearchLens.",
  },
};
