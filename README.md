# 🔥 HotNews Desktop (Windows)

![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6)
![Python](https://img.shields.io/badge/python-3.11%2B%20%7C%203.13-3776AB)
![License](https://img.shields.io/badge/license-MIT-green)

**HotNews** là ứng dụng Desktop dành cho Windows giúp tự động theo dõi, thu thập, gom cụm sự kiện trùng lặp, chấm điểm độ **Hot** và đọc tin tức chế độ sạch (không quảng cáo) từ báo chí Việt Nam, quốc tế, mạng xã hội công nghệ và các trang web tùy chỉnh.

---

## ✨ Tính năng chính

- **📡 Thu thập đa nguồn bất đồng bộ:** Tích hợp sẵn 16 nguồn tin uy tín (VnExpress, Tuổi Trẻ, Thanh Niên, Dân Trí, CafeF, VnEconomy, Google News VN, Hacker News, TechCrunch, The Verge, MIT Technology Review, Ars Technica...) và cho phép thêm nguồn **RSS/Atom**, **Reddit**, **Hacker News** hoặc **HTML Web Scraper** ngay trên giao diện.
- **🔥 Xếp hạng Tin Hot & Gom cụm đa nguồn:** Tự động nhận diện một sự kiện được nhiều tờ báo cùng đưa tin trong thời gian ngắn để đẩy lên bảng xếp hạng **Tin Hot**, kèm danh sách đối chiếu các báo cùng đăng.
- **📖 Chế độ Đọc sạch (Clean Reader Mode):** Tự động trích xuất nội dung bài báo gốc, loại bỏ hoàn toàn quảng cáo, banner và rác giao diện.
- **🤖 Tóm tắt nhanh & Bản tin Tổng hợp:** Tóm tắt bài dài thành 3–4 gạch đầu dòng hoặc tạo *Bản tin Nóng Tổng hợp* theo chuyên mục (hoạt động ngay lập tức với bộ trích xuất cục bộ miễn phí, hoặc kết nối **Gemini API / OpenAI / Ollama** trong Cài đặt).
- **🔍 Tìm kiếm toàn văn tức thì (SQLite FTS5):** Lưu trữ Local-first, đọc lại tin đã tải khi offline và tìm kiếm toàn văn dưới 10ms.
- **🪟 Tích hợp sâu Windows:** Chạy trong cửa sổ App riêng biệt (Edge WebView2), thu nhỏ xuống khay hệ thống (**System Tray**), thông báo góc màn hình (**Windows Toast Notification**) khi có tin siêu nóng, hỗ trợ kho chứng chỉ gốc Windows và cấu hình Proxy doanh nghiệp.

---

## 📂 Cấu trúc thư mục

```text
HotNews/
├── app/
│   ├── ai_service.py       # Tóm tắt bài viết & Bản tin tổng hợp (Gemini / OpenAI / Ollama / Local)
│   ├── collector.py        # Bộ thu thập bất đồng bộ đa nguồn (RSS, HN, Reddit, Scraper)
│   ├── config.py           # Cấu hình mặc định & danh sách nguồn tin gốc
│   ├── database.py         # SQLite3 WAL + chỉ mục tìm kiếm toàn văn FTS5
│   ├── extractor.py        # Trích xuất nội dung bài báo sạch quảng cáo (Clean Reader)
│   ├── hotness.py          # Thuật toán gom nhóm tin trùng & chấm điểm độ Hot
│   ├── http_client.py      # HTTP Client tích hợp Windows Cert Store & Proxy
│   ├── rss_parser.py       # Bộ phân tích XML chuẩn RSS 2.0 / RDF / Atom
│   ├── server.py           # Máy chủ API cục bộ & lập lịch cập nhật ngầm
│   └── static/             # Giao diện đọc tin 3 cột (HTML / CSS / JS, Dark & Light Mode)
├── data/
│   └── hotnews.ico         # Biểu tượng ứng dụng (CSDL hotnews.db tự sinh khi chạy)
├── tests/
│   └── test_hotnews.py     # Bộ kiểm thử tự động (pytest)
├── main.py                 # Điểm khởi chạy cửa sổ Desktop & System Tray
├── run_hotnews.vbs         # Chạy ứng dụng từ mã nguồn (ẩn cửa sổ Console)
├── build_exe.bat           # Đóng gói thành file thực thi độc lập HotNews.exe
├── requirements.txt        # Thư viện chạy ứng dụng
└── requirements-dev.txt    # Thư viện kiểm thử & đóng gói .exe
```

---

## 🚀 Cài đặt & Chạy từ mã nguồn

### 1. Clone dự án & cài đặt thư viện

```powershell
git clone <URL_REPO_CUA_BAN>
cd HotNews
pip install -r requirements.txt
```

### 2. Khởi chạy ứng dụng

- **Chạy chế độ cửa sổ chuẩn (không hiện khung đen Console):** Nhấp đúp `run_hotnews.vbs` hoặc `run_hotnews.bat`.
- **Chạy trực tiếp từ Terminal:**
  ```powershell
  python main.py
  ```

### 3. Chạy kiểm thử tự động (Tests)

```powershell
pip install -r requirements-dev.txt
pytest -v
```

### 4. Đóng gói ra file `HotNews.exe` độc lập

Nhấp đúp vào `build_exe.bat` (hoặc chạy lệnh bên dưới) để xuất file `HotNews.exe` ngay tại thư mục gốc:

```powershell
.\build_exe.bat
```

---

## ⌨️ Phím tắt đọc nhanh

| Phím | Chức năng |
| :--- | :--- |
| `J` / `K` | Chuyển bài tiếp theo / bài trước đó |
| `Space` | Cuộn trang nội dung bài đang đọc |
| `S` | Tóm tắt nhanh bài viết đang mở |
| `B` | Lưu / Bỏ lưu bài viết vào mục Đọc sau |
| `O` | Mở bài báo gốc trên trình duyệt mặc định |
| `R` | Cập nhật tin mới ngay lập tức |
| `/` | Đưa con trỏ vào thanh tìm kiếm toàn văn |

---

## 🔒 Bảo mật dữ liệu khi dùng Git

File `.gitignore` đã được cấu hình sẵn để **tự động loại trừ** `data/hotnews.db*` và `data/edge_app_profile/`. Nhờ đó lịch sử đọc tin, API Key AI cá nhân và cấu hình tài khoản Proxy của bạn luôn nằm an toàn trên máy cá nhân, không bao giờ bị đẩy nhầm lên Git.
