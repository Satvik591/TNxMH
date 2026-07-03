# TNxMH Collage Maker Bot (v15.3)

TNxMH is a production-ready, feature-rich Telegram Bot designed to automate custom photo collage generation and image editing. Built in Python, it features dynamic grid-compilation, real-time interactive adjustments, and credit-based account management.

---

## 🚀 Features

*   **Dynamic Grid Compiler:** Automatically compiles uploaded photos into the best-fit layout, or manually switch between **Horizontal**, **Vertical**, **Wide**, and **Landscape** grids.
*   **Real-Time Inline UI:** Edit and refine collages instantly using Telegram's callback query handlers (inline keyboard buttons) without re-uploading photos.
*   **Custom Alpha-Composite Watermarks:** Configurable text, font (Arial/Times), colors (White, Black, Yellow, Red, Blue), opacity levels (10% to 90%), and orientation (Horizontal/Vertical).
*   **Smart Enhancements & Tweaks:**
    *   *Screenshot UI Cropper:* Automatically crops phone UI elements (top 6% and bottom 7% of height) to clean up layout.
    *   *Enhancer:* Instantly adjusts contrast and applies high-fidelity sharpening filters to images.
    *   *Compression Engine:* Smartly downscales and compresses output to comply with Telegram API constraints (max 3000px, 5MB) while preserving 4K HD quality.
*   **Asynchronous Debounce Queue:** Handles bulk photo album uploads gracefully by waiting for all parts of an album before initiating collage creation.
*   **Monetization & DB System:** Integrates an **SQLite** database to track user trials, premium coin balances, and customizable default watermarks.
*   **Resilient Production Daemon:**
    *   *Multi-threading:* Spawns a background **Flask server** to handle external health checks (keeps the bot alive on free hosts).
    *   *Instance Lock:* Utilizes a file-based lock mechanism (`bot.lock`) to prevent duplicate running instances.
    *   *Retry Handlers:* Auto-retries image dispatching with network back-off limits.

---

## 🛠️ Technology Stack

*   **Core:** Python 3
*   **Framework:** `python-telegram-bot` (v20.7+)
*   **Image Processing:** Pillow (PIL)
*   **Database:** SQLite3
*   **Web Server:** Flask (for health monitoring/keep-alive endpoint)
*   **Concurreny & Tasks:** `asyncio`, Multi-threading

---

## ⚙️ Setup & Installation

### Local Development

1.  **Clone the Repository:**
    ```bash
    git clone https://github.com/Satvik591/TNxMH.git
    cd TNxMH
    ```

2.  **Install Dependencies:**
    ```bash
    pip install -r requirements.txt
    ```

3.  **Configure Environment Variables:**
    Create a `.env` file in the root directory and add your Telegram bot token:
    ```env
    TELEGRAM_TOKEN=your_telegram_bot_token_here
    ```

4.  **Run the Bot:**
    ```bash
    python bot.py
    ```

---

## 🤖 Bot Commands

### User Commands
*   `/start` - Initialize bot, check account type, active trials, and coin balance.
*   `/help` - View usage guide and editing options.
*   `/setwatermark <text>` - Configure default watermark text saved directly to your account.
*   `/pricing` - Display coin packages and purchasing options.

### Admin Commands
*   `/reset` - Resets free trials back to 5.
*   `/addcoins <user_id> <amount>` - Adds premium coins to a user's database entry.

---

## 📄 License

This project is open-source and available under the MIT License.
