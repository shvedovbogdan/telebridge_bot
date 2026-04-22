import asyncio
import os
import shutil
import tempfile

from telethon.errors import FloodWaitError
from telethon.tl.types import MessageMediaWebPage

from telethon_client import TelethonClient
from config import SOURCE_CHAT, TARGET_CHANNEL, DELAY_SECONDS

PROGRESS_FILE = "progress.txt"
ERROR_LOG = "errors.log"


def load_progress() -> int:
    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, "r", encoding="utf-8") as f:
                return int(f.read().strip())
        except Exception:
            return 0
    return 0


def save_progress(message_id: int):
    with open(PROGRESS_FILE, "w", encoding="utf-8") as f:
        f.write(str(message_id))


def log_error(text: str):
    with open(ERROR_LOG, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def short_text(text: str | None, length: int = 80) -> str:
    if not text:
        return ""
    return text.replace("\n", " ")[:length]


def has_real_content(msg) -> bool:
    return bool(
        msg.raw_text
        or msg.photo
        or msg.video
        or msg.document
        or msg.media
    )


def get_message_text(msg) -> str | None:
    return msg.raw_text or None


def get_message_entities(msg):
    return msg.entities or None


async def download_to_temp(msg):
    temp_dir = tempfile.mkdtemp(prefix="tg_transfer_")
    file_path = await msg.download_media(file=temp_dir)
    return file_path, temp_dir


async def cleanup_temp_dir(temp_dir: str | None):
    if not temp_dir:
        return
    try:
        shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception:
        pass


async def send_single_post(client, msg):
    """
    Відправка одного повідомлення зі збереженням форматування.
    Якщо file reference expired — файл завантажується і відправляється заново.
    """
    text = get_message_text(msg)
    entities = get_message_entities(msg)

    if isinstance(msg.media, MessageMediaWebPage):
        if text:
            await client.send_message(
                TARGET_CHANNEL,
                text,
                formatting_entities=entities,
                link_preview=True,
            )
        return

    if not msg.media and text:
        await client.send_message(
            TARGET_CHANNEL,
            text,
            formatting_entities=entities,
            link_preview=True,
        )
        return

    try:
        if msg.photo:
            await client.send_file(
                TARGET_CHANNEL,
                msg.photo,
                caption=text,
                formatting_entities=entities,
            )
            return

        if msg.video:
            await client.send_file(
                TARGET_CHANNEL,
                msg.video,
                caption=text,
                formatting_entities=entities,
            )
            return

        if msg.document:
            await client.send_file(
                TARGET_CHANNEL,
                msg.document,
                caption=text,
                formatting_entities=entities,
            )
            return

        if msg.media:
            await client.send_file(
                TARGET_CHANNEL,
                msg.media,
                caption=text,
                formatting_entities=entities,
            )
            return

    except Exception:
        file_path = None
        temp_dir = None
        try:
            file_path, temp_dir = await download_to_temp(msg)
            if file_path:
                await client.send_file(
                    TARGET_CHANNEL,
                    file_path,
                    caption=text,
                    formatting_entities=entities,
                )
                return
            raise RuntimeError("Не вдалося завантажити медіа для повторної відправки")
        finally:
            await cleanup_temp_dir(temp_dir)


async def send_album(client, album_messages):
    """
    Відправка альбому зі збереженням підпису і форматування.
    """
    files = []
    caption_text = None
    caption_entities = None

    for msg in album_messages:
        if caption_text is None and (msg.raw_text or msg.entities):
            caption_text = msg.raw_text or None
            caption_entities = msg.entities or None

        if msg.photo:
            files.append(msg.photo)
        elif msg.video:
            files.append(msg.video)
        elif msg.document:
            files.append(msg.document)

    if not files:
        if caption_text:
            await client.send_message(
                TARGET_CHANNEL,
                caption_text,
                formatting_entities=caption_entities,
                link_preview=True,
            )
        return

    try:
        await client.send_file(
            TARGET_CHANNEL,
            files,
            caption=caption_text,
            formatting_entities=caption_entities,
        )
        return

    except Exception:
        downloaded_files = []
        temp_dirs = []

        try:
            for msg in album_messages:
                if msg.photo or msg.video or msg.document or msg.media:
                    file_path, temp_dir = await download_to_temp(msg)
                    if file_path:
                        downloaded_files.append(file_path)
                        temp_dirs.append(temp_dir)

            if downloaded_files:
                await client.send_file(
                    TARGET_CHANNEL,
                    downloaded_files,
                    caption=caption_text,
                    formatting_entities=caption_entities,
                )
                return

            raise RuntimeError("Не вдалося завантажити файли альбому")

        finally:
            for temp_dir in temp_dirs:
                await cleanup_temp_dir(temp_dir)


async def send_with_retry(client, msg, index, total):
    try:
        await send_single_post(client, msg)
        return True

    except FloodWaitError as e:
        wait_time = int(e.seconds) + 5
        print(f"[{index}/{total}] FloodWait: чекаємо {wait_time} сек")
        await asyncio.sleep(wait_time)
        return await send_with_retry(client, msg, index, total)

    except Exception as e:
        error_text = f"[{index}/{total}] Помилка на source_message_id={msg.id}: {e}"
        print(error_text)
        log_error(error_text)
        return False


async def send_album_with_retry(client, album_messages, index, total):
    try:
        await send_album(client, album_messages)
        return True

    except FloodWaitError as e:
        wait_time = int(e.seconds) + 5
        print(f"[{index}/{total}] FloodWait на альбомі: чекаємо {wait_time} сек")
        await asyncio.sleep(wait_time)
        return await send_album_with_retry(client, album_messages, index, total)

    except Exception as e:
        ids = [m.id for m in album_messages]
        error_text = f"[{index}/{total}] Помилка на альбомі {ids}: {e}"
        print(error_text)
        log_error(error_text)
        return False


async def main():
    tg = TelethonClient()
    await tg.start()
    client = tg.get_client()

    source = await client.get_entity(SOURCE_CHAT)
    target = await client.get_entity(TARGET_CHANNEL)

    print("SOURCE =", getattr(source, "title", None) or getattr(source, "username", None) or source.id)
    print("TARGET =", getattr(target, "title", None) or getattr(target, "username", None) or target.id)

    last_processed_id = load_progress()
    print(f"Останній оброблений ID: {last_processed_id}")

    messages = []
    async for msg in client.iter_messages(source, reverse=True, limit=None):
        if msg.id > last_processed_id:
            messages.append(msg)

    total = len(messages)
    print(f"Знайдено нових повідомлень: {total}")

    if total == 0:
        print("Нових повідомлень для переносу немає")
        return

    i = 0
    processed = 0

    while i < len(messages):
        msg = messages[i]

        if not has_real_content(msg):
            processed += 1
            print(f"[{processed}/{total}] Пропуск службового/порожнього повідомлення | id={msg.id}")
            save_progress(msg.id)
            i += 1
            continue

        if msg.grouped_id:
            album = [msg]
            j = i + 1

            while j < len(messages) and messages[j].grouped_id == msg.grouped_id:
                album.append(messages[j])
                j += 1

            caption_preview = None
            for item in album:
                if item.raw_text:
                    caption_preview = item.raw_text
                    break

            processed += len(album)
            ids_preview = f"{album[0].id}-{album[-1].id}"

            print(
                f"[{processed}/{total}] Альбом ({len(album)} файлів) | "
                f"ids={ids_preview} | {short_text(caption_preview)}"
            )

            success = await send_album_with_retry(client, album, processed, total)

            if success:
                save_progress(album[-1].id)
                print(f"[{processed}/{total}] OK | progress={album[-1].id}")

            print(f"Чекаємо {DELAY_SECONDS} сек...\n")
            await asyncio.sleep(DELAY_SECONDS)

            i = j
            continue

        processed += 1
        print(
            f"[{processed}/{total}] id={msg.id} | "
            f"forward={'yes' if msg.fwd_from else 'no'} | "
            f"{short_text(msg.raw_text)}"
        )

        success = await send_with_retry(client, msg, processed, total)

        if success:
            save_progress(msg.id)
            print(f"[{processed}/{total}] OK | progress={msg.id}")

        print(f"Чекаємо {DELAY_SECONDS} сек...\n")
        await asyncio.sleep(DELAY_SECONDS)

        i += 1

    print("✅ Перенос завершено")


if __name__ == "__main__":
    asyncio.run(main())
