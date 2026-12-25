"""Every sentence the server says. The code is in English, and Vietnamese is looked up by the English sentence."""
from contextvars import ContextVar

LANG = ContextVar("lang", default="en")

VI = {
    "Not allowed.": "Không cho phép.",
    "Please sign in first.": "Đăng nhập trước đã.",
    "Sign-in did not go through. Please try again.": "Đăng nhập chưa thành công, hãy thử lại.",
    "Clerk could not be reached. Check the connection and try again.": "Không hỏi được Clerk. Kiểm tra mạng rồi thử lại.",
    "{who} is not allowed into this app.": "{who} chưa được phép vào app này.",
    "This account has no verified email address.": "Tài khoản này chưa có email nào được xác minh.",
    "CLERK_SECRET_KEY is not right. Check the settings of the server.": "CLERK_SECRET_KEY chưa đúng. Xem lại cài đặt của máy chủ.",
    "Your songs could not be reached. Check the connection and try again.": "Không lấy được bài nhạc. Kiểm tra mạng rồi thử lại.",
    "The database is asleep. Open supabase.com, choose this project and press Restore.":
        "Database đang ngủ. Mở supabase.com, chọn project này rồi bấm Restore.",
    "This was interrupted. Please transcribe it again.": "Bị ngắt giữa chừng, hãy chép lại.",
    "This piece was not found.": "Không thấy bài này.",
    "This piece is still being transcribed.": "Bài này chưa chép xong.",
    "Something went wrong with this piece. Please try again.": "Có lỗi khi chép bài này, hãy thử lại.",
    "YouTube video": "Video YouTube",
    "Untitled": "Không tên",
    "As played by {artist}": "Theo bản chơi của {artist}",
    "{key}, {meter}, {bpm} quarter notes per minute": "{key}, nhịp {meter}, {bpm} nốt đen mỗi phút",
    "{note} major": "{note} trưởng",
    "{note} minor": "{note} thứ",
    "This sheet could not be drawn.": "Không vẽ được sheet này.",
    "That format is not available.": "Không có định dạng này.",
    "Only YouTube links work here. For anything else, download it and choose the file.":
        "Chỉ nhận link YouTube. Nguồn khác thì tải về rồi chọn file.",
    "This video is live, so it cannot be transcribed yet.": "Video đang phát trực tiếp, chưa chép được.",
    "This video is longer than {minutes} minutes.": "Video dài hơn {minutes} phút.",
    "This file is longer than {minutes} minutes.": "File dài hơn {minutes} phút.",
    "YouTube refused this video: {why}": "YouTube không cho lấy video này: {why}",
    "The audio of this video could not be downloaded.": "Không tải được audio của video này.",
    "This file has no sound, or is not video or audio.": "File này không có tiếng, hoặc không phải video hay audio.",
    "This file could not be read: {why}": "Không đọc được file này: {why}",
    "No piano was heard in this recording.": "Không nghe thấy tiếng piano trong bản thu này.",
    "Telegram rejected this code. Copy the latest one from BotFather.": "Telegram không nhận mã này. Chép lại mã mới nhất từ BotFather.",
    "The bot is blocked. Open it in Telegram, press Start, then send again.":
        "Bot đang bị chặn. Mở bot trong Telegram, bấm Start rồi gửi lại.",
    "Telegram returned error {code}. Try again later.": "Telegram báo lỗi {code}, hãy thử lại sau.",
    "Telegram could not be reached. Check the connection and try again.": "Không gọi được Telegram. Kiểm tra mạng rồi thử lại.",
    "No code found in what you pasted. It looks like 123456789:AAH…":
        "Không thấy mã trong đoạn vừa dán. Mã có dạng 123456789:AAH…",
    "No Telegram bot is connected yet.": "Chưa nối bot Telegram.",
    "This bot no longer works. Press again to connect another one.": "Bot này không còn dùng được. Bấm lại để nối bot khác.",
    "The bot has not heard from this person. Press Start in the bot and try again.":
        "Không thấy người này trong bot. Bấm Start trong bot rồi thử lại.",
}


def say(text: str, **values) -> str:
    if LANG.get() == "vi":
        text = VI.get(text, text)
    return text.format(**values) if values else text
