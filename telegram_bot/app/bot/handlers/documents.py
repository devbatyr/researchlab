import logging
import os
import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from ...config import Settings
from ...services.delivery import escape_html

logger = logging.getLogger("researchlab-handlers-documents")
router = Router()


@router.message(F.document)
async def handle_document(message: Message, bot: Bot, settings: Settings):
    doc = message.document
    if not doc:
        return

    # 1. Sanitize file name & prevent path traversal
    raw_name = doc.file_name or f"doc_{doc.file_unique_id}"
    base_name = os.path.basename(raw_name)
    sanitized_name = re.sub(r"[^\w.\- ]", "_", base_name).strip()
    if not sanitized_name:
        sanitized_name = f"doc_{doc.file_unique_id}"

    # 2. Whitelist file extensions
    ext = os.path.splitext(sanitized_name)[1].lower()
    if ext not in settings.upload_allowed_ext:
        allowed_str = ", ".join(sorted(settings.upload_allowed_ext))
        await message.reply(
            f"❌ Недопустимый формат файла <code>{escape_html(ext)}</code>.\n"
            f"Разрешены: <code>{escape_html(allowed_str)}</code>",
            parse_mode="HTML"
        )
        return

    # 3. File size limit
    max_bytes = settings.upload_max_mb * 1024 * 1024
    if (doc.file_size or 0) > max_bytes:
        await message.reply(
            f"❌ Файл слишком большой ({round((doc.file_size or 0) / (1024 * 1024), 1)} МБ).\n"
            f"Максимально допустимый размер: {settings.upload_max_mb} МБ."
        )
        return

    os.makedirs(settings.my_docs_dir, exist_ok=True)

    # 4. Handle duplicates with suffix
    target_path = os.path.join(settings.my_docs_dir, sanitized_name)
    name_stem, ext_stem = os.path.splitext(sanitized_name)
    counter = 1
    while os.path.exists(target_path):
        target_path = os.path.join(settings.my_docs_dir, f"{name_stem}_{counter}{ext_stem}")
        counter += 1

    final_name = os.path.basename(target_path)
    file_info = await bot.get_file(doc.file_id)
    await bot.download_file(file_info.file_path, target_path)

    await message.reply(
        f"📥 Документ сохранен: <code>{escape_html(final_name)}</code>\n\n"
        f"Теперь вы можете исследовать локальные документы, переключив источник на <b>«📁 Мои документы»</b> в настройках.",
        parse_mode="HTML"
    )
