import os
import struct
import threading
import queue
import tkinter as tk
from functools import partial
from tkinter import ttk, filedialog, messagebox
from typing import Any, Optional

from PIL import Image, ImageTk

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({
    ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".png", ".pcx"
})

type ImageRow = dict[str, str | int | None]


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} ГБ"


def format_dpi(value: float) -> str:
    value = round(value, 2)

    if value == int(value):
        value = int(value)

    return f"{value} dpi"


def calculate_dpi(pixel_size: int, physical_size: float, unit: str) -> Optional[float]:
    if pixel_size <= 0 or physical_size <= 0:
        return None

    if unit == "мм":
        inches = physical_size / 25.4
    elif unit == "см":
        inches = physical_size / 2.54
    elif unit == "дюймы":
        inches = physical_size
    else:
        return None

    if inches <= 0:
        return None

    return pixel_size / inches


def create_empty_row(file_name: str) -> ImageRow:
    return {
        "file_name": file_name,
        "file_size": "",
        "width": None,
        "height": None,
        "dpi_x": "",
        "dpi_y": "",
        "color_depth": "",
        "compression": "",
        "extra": "",
        "status": "OK",
    }


def parse_bmp(path: str, file_size: int) -> ImageRow:
    row = create_empty_row(os.path.basename(path))
    row["file_size"] = format_bytes(file_size)

    with open(path, "rb") as file:
        header = file.read(54)

    if len(header) < 54 or header[:2] != b"BM":
        row["status"] = "Не распознан"
        row["extra"] = "Некорректная сигнатура BMP"
        return row

    declared_size = struct.unpack_from("<I", header, 2)[0]
    pixel_offset = struct.unpack_from("<I", header, 10)[0]
    header_size = struct.unpack_from("<I", header, 14)[0]
    width = struct.unpack_from("<i", header, 18)[0]
    height = struct.unpack_from("<i", header, 22)[0]
    planes = struct.unpack_from("<H", header, 26)[0]
    bits_per_pixel = struct.unpack_from("<H", header, 28)[0]
    compression_code = struct.unpack_from("<I", header, 30)[0]
    x_pixels_per_meter = struct.unpack_from("<i", header, 38)[0]
    y_pixels_per_meter = struct.unpack_from("<i", header, 42)[0]

    compression_names = {
        0: "BI_RGB / без сжатия",
        1: "BI_RLE8",
        2: "BI_RLE4",
        3: "BI_BITFIELDS",
        4: "BI_JPEG",
        5: "BI_PNG",
    }

    palette_colors = 0

    if bits_per_pixel <= 8 and header_size >= 40:
        palette_colors = struct.unpack_from("<I", header, 46)[0]

        if palette_colors == 0:
            palette_colors = 2 ** bits_per_pixel

    dpi_x = x_pixels_per_meter * 0.0254 if x_pixels_per_meter > 0 else 0
    dpi_y = y_pixels_per_meter * 0.0254 if y_pixels_per_meter > 0 else 0

    row.update({
        "width": width,
        "height": abs(height),
        "dpi_x": format_dpi(dpi_x) if dpi_x > 0 else "Не указано",
        "dpi_y": format_dpi(dpi_y) if dpi_y > 0 else "Не указано",
        "color_depth": f"{bits_per_pixel} бит/пиксель",
        "compression": compression_names.get(
            compression_code,
            f"Неизвестный код {compression_code}",
        ),
        "extra": (
            f"Размер заголовка: {header_size} байт; "
            f"плоскостей: {planes}; "
            f"смещение пикселей: {pixel_offset}; "
            f"цветов в палитре: {palette_colors}; "
            f"заявленный размер файла: {declared_size} байт"
        ),
    })

    if declared_size not in (0, file_size):
        row["status"] = "Ошибка"
        row["extra"] += (
            f"; Заявленный размер файла не совпадает с фактическим "
            f"({file_size} байт)"
        )

    return row


def parse_gif(path: str, file_size: int) -> ImageRow:
    row = create_empty_row(os.path.basename(path))
    row["file_size"] = format_bytes(file_size)

    with open(path, "rb") as file:
        data = file.read()

    if len(data) < 13 or data[:6] not in (b"GIF87a", b"GIF89a"):
        row["status"] = "Не распознан"
        row["extra"] = "Некорректная сигнатура GIF"
        return row

    width = struct.unpack_from("<H", data, 6)[0]
    height = struct.unpack_from("<H", data, 8)[0]
    packed_field = data[10]

    global_palette_flag = (packed_field >> 7) & 1
    palette_size_bits = (packed_field & 0b111) + 1
    global_palette_colors = 2 ** palette_size_bits if global_palette_flag else 0

    position = 13

    if global_palette_flag:
        position += global_palette_colors * 3

    frame_count = 0
    graphic_control_count = 0
    comment_count = 0
    application_extension_count = 0
    transparent_index: Optional[int] = None
    loop_count: Optional[int] = None

    while position < len(data):
        block_type = data[position]
        position += 1

        if block_type == 0x21:
            extension_label = data[position]
            position += 1

            if extension_label == 0xF9:
                graphic_control_count += 1

                if position + 4 <= len(data):
                    packed = data[position]
                    transparent_flag = packed & 1

                    if transparent_flag:
                        transparent_index = data[position + 4]

                position += 6

            elif extension_label == 0xFE:
                comment_count += 1

                while position < len(data):
                    block_size = data[position]
                    position += 1

                    if block_size == 0:
                        break

                    position += block_size

            elif extension_label == 0xFF:
                application_extension_count += 1

                if position + 11 <= len(data):
                    application_id = data[position:position + 11]

                    if application_id.startswith(b"NETSCAPE"):
                        position += 11

                        if position < len(data):
                            sub_block_size = data[position]
                            position += 1

                            if sub_block_size >= 3 and position + 3 <= len(data):
                                loop_count = struct.unpack_from(
                                    "<H", data, position + 1
                                )[0]

                        while position < len(data):
                            block_size = data[position]
                            position += 1

                            if block_size == 0:
                                break

                            position += block_size
                    else:
                        while position < len(data):
                            block_size = data[position]
                            position += 1

                            if block_size == 0:
                                break

                            position += block_size
                else:
                    break

            else:
                while position < len(data):
                    block_size = data[position]
                    position += 1

                    if block_size == 0:
                        break

                    position += block_size

        elif block_type == 0x2C:
            frame_count += 1

            if position + 9 > len(data):
                break

            local_packed_field = data[position + 9]
            local_palette_flag = (local_packed_field >> 7) & 1
            local_palette_size_bits = (local_packed_field & 0b111) + 1

            position += 10

            if local_palette_flag:
                position += (2 ** local_palette_size_bits) * 3

            if position < len(data):
                lzw_minimum_code_size = data[position]
                position += 1

                if lzw_minimum_code_size == 0:
                    continue

            while position < len(data):
                block_size = data[position]
                position += 1

                if block_size == 0:
                    break

                position += block_size

        elif block_type == 0x3B:
            break

        else:
            break

    is_complete = data.endswith(b"\x3b")

    row.update({
        "width": width,
        "height": height,
        "dpi_x": "Не поддерживается",
        "dpi_y": "Не поддерживается",
        "color_depth": "8 бит/пиксель (P)",
        "compression": "LZW",
        "extra": (
            f"Версия: {data[:6].decode('ascii')}; "
            f"глобальная палитра: {global_palette_colors} цветов; "
            f"кадров: {frame_count}; "
            f"графических блоков: {graphic_control_count}; "
            f"комментариев: {comment_count}; "
            f"приложений-расширений: {application_extension_count}"
        ),
    })

    if transparent_index is not None:
        row["extra"] += f"; прозрачный индекс: {transparent_index}"

    if loop_count is not None:
        row["extra"] += (
            f"; циклов: {loop_count if loop_count != 0 else 'бесконечно'}"
        )

    if frame_count > 1:
        row["extra"] += "; анимированный GIF"

    if not is_complete:
        row["status"] = "Ошибка"
        row["extra"] += "; GIF обрезан: отсутствует завершающий байт 3B"

    return row


def parse_png(path: str, file_size: int) -> ImageRow:
    row = create_empty_row(os.path.basename(path))
    row["file_size"] = format_bytes(file_size)

    with open(path, "rb") as file:
        data = file.read()

    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        row["status"] = "Не распознан"
        row["extra"] = "Некорректная сигнатура PNG"
        return row

    ihdr_data = data[16:29]

    if len(ihdr_data) < 13 or data[12:16] != b"IHDR":
        row["status"] = "Ошибка"
        row["extra"] = "Не найден обязательный блок IHDR"
        return row

    width = struct.unpack(">I", ihdr_data[0:4])[0]
    height = struct.unpack(">I", ihdr_data[4:8])[0]
    bit_depth = ihdr_data[8]
    color_type = ihdr_data[9]
    compression_method = ihdr_data[10]
    filter_method = ihdr_data[11]
    interlace_method = ihdr_data[12]

    color_type_names = {
        0: ("Оттенки серого", bit_depth),
        2: ("RGB", bit_depth * 3),
        3: ("Палитра", bit_depth),
        4: ("Оттенки серого + альфа", bit_depth * 2),
        6: ("RGBA", bit_depth * 4),
    }

    color_name, color_depth = color_type_names.get(
        color_type,
        (f"Неизвестный тип {color_type}", 0),
    )

    position = 8
    has_iend = False
    has_transparency = False
    has_icc = False
    has_gamma = False
    gamma_value: Optional[float] = None
    palette_colors = 0
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None

    while position + 8 <= len(data):
        chunk_length = struct.unpack_from(">I", data, position)[0]
        chunk_type = data[position + 4:position + 8]
        chunk_data_start = position + 8
        chunk_data_end = chunk_data_start + chunk_length

        if chunk_data_end + 4 > len(data):
            break

        chunk_data = data[chunk_data_start:chunk_data_end]

        if chunk_type == b"pHYs" and len(chunk_data) == 9:
            x_pixels_per_unit = struct.unpack_from(">I", chunk_data, 0)[0]
            y_pixels_per_unit = struct.unpack_from(">I", chunk_data, 4)[0]
            unit = chunk_data[8]

            if unit == 1 and x_pixels_per_unit > 0 and y_pixels_per_unit > 0:
                dpi_x = x_pixels_per_unit * 0.0254
                dpi_y = y_pixels_per_unit * 0.0254

        elif chunk_type == b"PLTE":
            palette_colors = chunk_length // 3

        elif chunk_type == b"tRNS":
            has_transparency = True

        elif chunk_type == b"iCCP":
            has_icc = True

        elif chunk_type == b"gAMA" and len(chunk_data) == 4:
            has_gamma = True
            gamma_value = struct.unpack(">I", chunk_data)[0] / 100000.0

        elif chunk_type == b"IEND":
            has_iend = True
            break

        position = chunk_data_end + 4

    row.update({
        "width": width,
        "height": height,
        "dpi_x": format_dpi(dpi_x) if dpi_x else "Не указано",
        "dpi_y": format_dpi(dpi_y) if dpi_y else "Не указано",
        "color_depth": f"{color_depth} бит/пиксель ({color_name})",
        "compression": "Deflate/zlib",
        "extra": (
            f"Бит на канал: {bit_depth}; "
            f"тип цвета: {color_name}; "
            f"сжатие: {compression_method}; "
            f"фильтр: {filter_method}; "
            f"чересстрочность: {interlace_method}"
        ),
    })

    if palette_colors:
        row["extra"] += f"; палитра: {palette_colors} цветов"

    if has_transparency:
        row["extra"] += "; прозрачность присутствует"

    if has_icc:
        row["extra"] += "; ICC-профиль присутствует"

    if has_gamma:
        row["extra"] += f"; gamma: {gamma_value}"

    if not has_iend:
        row["status"] = "Ошибка"
        row["extra"] += "; PNG обрезан: отсутствует блок IEND"

    return row


def parse_jpeg(path: str, file_size: int) -> ImageRow:
    row = create_empty_row(os.path.basename(path))
    row["file_size"] = format_bytes(file_size)

    with open(path, "rb") as file:
        data = file.read()

    if len(data) < 4 or data[:2] != b"\xff\xd8":
        row["status"] = "Не распознан"
        row["extra"] = "Некорректная сигнатура JPEG"
        return row

    position = 2
    width: Optional[int] = None
    height: Optional[int] = None
    bits_per_sample: Optional[int] = None
    components: Optional[int] = None
    quantization_tables: list[int] = []
    has_exif = False
    has_icc = False
    has_jfif = False
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None

    while position + 4 <= len(data):
        if data[position] != 0xFF:
            position += 1
            continue

        marker = data[position + 1]

        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            position += 2
            continue

        if marker == 0xD9:
            position += 2
            break

        if position + 4 > len(data):
            break

        segment_length = struct.unpack_from(">H", data, position + 2)[0]
        segment_data_start = position + 4
        segment_data_end = segment_data_start + segment_length - 2

        if segment_data_end > len(data):
            row["status"] = "Ошибка"
            row["extra"] = "JPEG обрезан: незавершённый сегмент маркера"
            return row

        segment = data[segment_data_start:segment_data_end]

        if marker == 0xE0 and segment.startswith(b"JFIF\x00"):
            has_jfif = True
            units = segment[7]
            x_density = struct.unpack_from(">H", segment, 8)[0]
            y_density = struct.unpack_from(">H", segment, 10)[0]

            if units == 1 and x_density > 0 and y_density > 0:
                dpi_x = float(x_density)
                dpi_y = float(y_density)

        elif marker == 0xE1 and segment.startswith(b"Exif\x00\x00"):
            has_exif = True

        elif marker == 0xE2 and segment.startswith(b"ICC_PROFILE\x00"):
            has_icc = True

        elif marker == 0xDB:
            remaining = segment
            offset = 0

            while offset < len(remaining):
                table_info = remaining[offset]
                table_id = table_info & 0x0F
                quantization_tables.append(table_id)

                precision = (table_info >> 4) & 0x0F
                table_size = 64 if precision == 0 else 128
                offset += 1 + table_size

        elif marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                        0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if len(segment) >= 6:
                bits_per_sample = segment[0]
                height = struct.unpack_from(">H", segment, 1)[0]
                width = struct.unpack_from(">H", segment, 3)[0]
                components = segment[5]

        if marker == 0xDA:
            break

        position = segment_data_end

    is_complete = data.endswith(b"\xff\xd9")

    if width is None or height is None:
        row["status"] = "Ошибка"
        row["extra"] = "Не найден маркер SOF с размерами изображения"
        return row

    if components == 1:
        color_depth_text = "8 бит/пиксель (L)"
    elif components == 3:
        color_depth_text = "24 бит/пиксель (YCbCr/RGB)"
    elif components == 4:
        color_depth_text = "32 бит/пиксель (CMYK)"
    else:
        color_depth_text = (
            f"{(bits_per_sample or 0) * (components or 0)} бит/пиксель"
        )

    details = [
        f"Таблиц квантования: {len(quantization_tables)}",
        f"Идентификаторы таблиц: {quantization_tables}",
        f"Компонентов: {components}",
        f"Бит на компонент: {bits_per_sample}",
        f"JFIF: {'присутствует' if has_jfif else 'отсутствует'}",
        f"EXIF: {'присутствует' if has_exif else 'отсутствует'}",
        f"ICC-профиль: {'присутствует' if has_icc else 'отсутствует'}",
    ]

    if quantization_tables:
        first_table_offset = data.find(b"\xff\xdb") + 5
        first_values = list(data[first_table_offset:first_table_offset + 8])
        details.append(f"Первые значения таблицы: {first_values}")

    row.update({
        "width": width,
        "height": height,
        "dpi_x": format_dpi(dpi_x) if dpi_x else "Не указано",
        "dpi_y": format_dpi(dpi_y) if dpi_y else "Не указано",
        "color_depth": color_depth_text,
        "compression": "JPEG",
        "extra": "; ".join(details),
    })

    if not is_complete:
        row["status"] = "Ошибка"
        row["extra"] += "; JPEG обрезан: отсутствует маркер EOI FF D9"

    return row


def parse_tiff(path: str, file_size: int) -> ImageRow:
    row = create_empty_row(os.path.basename(path))
    row["file_size"] = format_bytes(file_size)

    with open(path, "rb") as file:
        data = file.read()

    if len(data) < 8 or data[:2] not in (b"II", b"MM"):
        row["status"] = "Не распознан"
        row["extra"] = "Некорректная сигнатура TIFF"
        return row

    byte_order = "<" if data[:2] == b"II" else ">"

    magic = struct.unpack_from(byte_order + "H", data, 2)[0]

    if magic != 42:
        row["status"] = "Ошибка"
        row["extra"] = "Поддерживаются только классические TIFF-файлы"
        return row

    first_ifd_offset = struct.unpack_from(byte_order + "I", data, 4)[0]

    if first_ifd_offset + 2 > len(data):
        row["status"] = "Ошибка"
        row["extra"] = "TIFF обрезан: нет первого IFD"
        return row

    ifd_offsets: list[int] = []
    current_ifd_offset = first_ifd_offset

    while current_ifd_offset != 0 and current_ifd_offset + 2 <= len(data):
        ifd_offsets.append(current_ifd_offset)

        entry_count = struct.unpack_from(
            byte_order + "H", data, current_ifd_offset
        )[0]

        next_ifd_position = current_ifd_offset + 2 + entry_count * 12

        if next_ifd_position + 4 > len(data):
            break

        current_ifd_offset = struct.unpack_from(
            byte_order + "I", data, next_ifd_position
        )[0]

    first_ifd = ifd_offsets[0]
    entry_count = struct.unpack_from(byte_order + "H", data, first_ifd)[0]

    tags: dict[int, tuple[int, int, int, int]] = {}

    for index in range(entry_count):
        entry_offset = first_ifd + 2 + index * 12

        if entry_offset + 12 > len(data):
            break

        tag, field_type, value_count = struct.unpack_from(
            byte_order + "HHI", data, entry_offset
        )

        value_offset = struct.unpack_from(
            byte_order + "I", data, entry_offset + 8
        )[0]

        tags[tag] = (field_type, value_count, value_offset, entry_offset)

    def read_tag(tag: int) -> Any:
        if tag not in tags:
            return None

        field_type, value_count, value_offset, entry_offset = tags[tag]

        type_sizes = {
            1: 1, 2: 1, 3: 2, 4: 4, 5: 8,
            6: 1, 7: 1, 8: 2, 9: 4, 10: 8,
        }

        type_size = type_sizes.get(field_type)

        if type_size is None:
            return None

        total_size = type_size * value_count

        if total_size <= 4:
            value_position = entry_offset + 8
        else:
            value_position = value_offset

        if value_position + total_size > len(data):
            return None

        if field_type == 3:
            values = struct.unpack_from(
                f"{byte_order}{value_count}H", data, value_position
            )

        elif field_type == 4:
            values = struct.unpack_from(
                f"{byte_order}{value_count}I", data, value_position
            )

        elif field_type == 5:
            values = struct.unpack_from(
                f"{byte_order}{value_count * 2}I", data, value_position
            )

            result = []

            for index in range(0, len(values), 2):
                numerator = values[index]
                denominator = values[index + 1]

                if denominator == 0:
                    result.append(None)
                else:
                    result.append(numerator / denominator)

            return result[0] if value_count == 1 else result

        else:
            return None

        return values[0] if value_count == 1 else values

    width = read_tag(256)
    height = read_tag(257)
    bits_per_sample = read_tag(258)
    compression_code = read_tag(259)
    x_resolution = read_tag(282)
    y_resolution = read_tag(283)
    resolution_unit = read_tag(296)

    compression_names = {
        1: "Без сжатия (raw)",
        2: "CCITT Group 3",
        3: "CCITT Group 3",
        4: "CCITT Group 4",
        5: "LZW",
        6: "JPEG (старый)",
        7: "JPEG",
        8: "Deflate/zlib",
        32773: "PackBits",
    }

    if isinstance(bits_per_sample, tuple):
        bits_per_sample_value = bits_per_sample[0]
    else:
        bits_per_sample_value = bits_per_sample

    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None

    if isinstance(x_resolution, (int, float)) and x_resolution > 0:
        dpi_x = float(x_resolution)

        if resolution_unit == 3:
            dpi_x *= 2.54

    if isinstance(y_resolution, (int, float)) and y_resolution > 0:
        dpi_y = float(y_resolution)

        if resolution_unit == 3:
            dpi_y *= 2.54

    row.update({
        "width": width if width is not None else "",
        "height": height if height is not None else "",
        "dpi_x": format_dpi(dpi_x) if dpi_x else "Не указано",
        "dpi_y": format_dpi(dpi_y) if dpi_y else "Не указано",
        "color_depth": (
            f"{bits_per_sample_value} бит/канал"
            if bits_per_sample_value else "Не указано"
        ),
        "compression": compression_names.get(
            compression_code,
            f"Код {compression_code}" if compression_code else "Не указано",
        ),
        "extra": (
            f"Страниц/IFD: {len(ifd_offsets)}; "
            f"тегов в первом IFD: {entry_count}; "
            f"единица разрешения: "
            f"{resolution_unit if resolution_unit else 'не задана'}"
        ),
    })

    return row


def parse_pcx(path: str, file_size: int) -> ImageRow:
    row = create_empty_row(os.path.basename(path))
    row["file_size"] = format_bytes(file_size)

    with open(path, "rb") as file:
        header = file.read(128)

    if len(header) < 128 or header[0] != 10:
        row["status"] = "Не распознан"
        row["extra"] = "Некорректная сигнатура PCX"
        return row

    version = header[1]
    encoding = header[2]
    bits_per_plane = header[3]
    left, top, right, bottom = struct.unpack_from("<4H", header, 4)
    horizontal_dpi, vertical_dpi = struct.unpack_from("<2H", header, 12)
    planes = header[65]

    width = right - left + 1
    height = bottom - top + 1
    color_depth = bits_per_plane * planes

    header_size_valid = (
        0 < width <= 100000
        and 0 < height <= 100000
        and left <= right
        and top <= bottom
    )

    if not header_size_valid:
        row["status"] = "Ошибка"
        row["extra"] = (
            "Некорректные размеры в PCX-заголовке; "
            f"вычислено: {width} x {height} px"
        )
        return row

    if bits_per_plane == 8 and planes == 3:
        color_depth_text = "24 бит/пиксель (RGB)"
    elif bits_per_plane == 8 and planes == 4:
        color_depth_text = "32 бит/пиксель (RGBA)"
    elif bits_per_plane == 8 and planes == 1:
        color_depth_text = "8 бит/пиксель (L или P)"
    elif bits_per_plane == 4 and planes == 1:
        color_depth_text = "4 бит/пиксель (P)"
    elif bits_per_plane == 1 and planes == 1:
        color_depth_text = "1 бит/пиксель (1)"
    else:
        color_depth_text = f"{color_depth} бит/пиксель"

    compression = (
        "RLE" if encoding == 1
        else "Без сжатия" if encoding == 0
        else f"Неизвестный код {encoding}"
    )

    if bits_per_plane == 1 and planes == 1:
        palette_info = "2 цвета (монохром)"
    elif bits_per_plane == 4 and planes == 1:
        palette_info = "16 цветов, палитра в заголовке"
    elif bits_per_plane == 8 and planes == 1:
        palette_info = "до 256 цветов, палитра в конце файла"
    elif bits_per_plane == 8 and planes == 3:
        palette_info = "24-bit True Color"
    elif bits_per_plane == 8 and planes == 4:
        palette_info = "32-bit с альфа-каналом"
    else:
        palette_info = "Нестандартная комбинация бит и плоскостей"

    row.update({
        "width": width,
        "height": height,
        "dpi_x": format_dpi(horizontal_dpi) if horizontal_dpi else "Не указано",
        "dpi_y": format_dpi(vertical_dpi) if vertical_dpi else "Не указано",
        "color_depth": color_depth_text,
        "compression": compression,
        "extra": (
            f"Версия формата: {version}; "
            f"бит/плоскость: {bits_per_plane}; "
            f"плоскостей: {planes}; "
            f"{palette_info}"
        ),
    })

    return row


def collect_file_info(path: str) -> ImageRow:
    extension = os.path.splitext(path)[1].lower()

    try:
        file_size = os.path.getsize(path)
    except OSError as exc:
        row = create_empty_row(os.path.basename(path))
        row["status"] = "Ошибка"
        row["extra"] = f"Ошибка доступа к файлу: {exc}"
        return row

    try:
        if extension in (".jpg", ".jpeg"):
            return parse_jpeg(path, file_size)

        if extension == ".gif":
            return parse_gif(path, file_size)

        if extension in (".tif", ".tiff"):
            return parse_tiff(path, file_size)

        if extension == ".bmp":
            return parse_bmp(path, file_size)

        if extension == ".png":
            return parse_png(path, file_size)

        if extension == ".pcx":
            return parse_pcx(path, file_size)

        row = create_empty_row(os.path.basename(path))
        row["status"] = "Не распознан"
        row["extra"] = "Формат не поддерживается"
        return row

    except (OSError, struct.error, ValueError, IndexError) as exc:
        row = create_empty_row(os.path.basename(path))
        row["file_size"] = format_bytes(file_size)
        row["status"] = "Ошибка"
        row["extra"] = f"Ошибка разбора файла: {exc}"
        return row


class ImageInfoApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()

        self.title("Информация об изображениях")
        self.geometry("1500x750")

        self.folder = tk.StringVar()
        self.recursive = tk.BooleanVar(value=True)

        self.worker: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.result_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.total_files = 0
        self.processed_files = 0

        self.rows_by_item: dict[str, ImageRow] = {}
        self.details_preview_images: dict[str, ImageTk.PhotoImage] = {}

        self.progress: ttk.Progressbar = ttk.Progressbar(self, mode="determinate")
        self.status_label: ttk.Label = ttk.Label(self, text="Готово")
        self.tree: ttk.Treeview = ttk.Treeview(self)

        self.build_ui()
        self.after(100, partial(self.process_queue))

    def build_ui(self) -> None:
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        ttk.Label(top, text="Папка:").pack(side="left")

        ttk.Entry(top, textvariable=self.folder).pack(
            side="left", fill="x", expand=True, padx=8
        )

        ttk.Button(top, text="Выбрать...", command=self.choose_folder).pack(side="left")
        ttk.Button(top, text="Старт", command=self.start_scan).pack(side="left", padx=6)
        ttk.Button(top, text="Стоп", command=self.stop_scan).pack(side="left")

        options = ttk.Frame(self, padding=(10, 0))
        options.pack(fill="x")

        ttk.Checkbutton(
            options,
            text="Включая подпапки",
            variable=self.recursive,
        ).pack(side="left")

        self.progress.pack(fill="x", padx=10, pady=8)
        self.status_label.pack(fill="x", padx=10)

        columns: tuple[str, ...] = (
            "file_name", "file_size", "width", "height",
            "dpi_x", "dpi_y", "color_depth", "compression", "extra", "status",
        )

        headings: dict[str, str] = {
            "file_name": "Имя файла",
            "file_size": "Размер файла",
            "width": "Ширина, px",
            "height": "Высота, px",
            "dpi_x": "DPI по X",
            "dpi_y": "DPI по Y",
            "color_depth": "Глубина цвета",
            "compression": "Сжатие",
            "extra": "Дополнительные данные",
            "status": "Статус",
        }

        table_frame = ttk.Frame(self, padding=10)
        table_frame.pack(fill="both", expand=True)

        self.tree.destroy()
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings")

        for column in columns:
            anchor: Any = "w" if column in ("file_name", "extra") else "center"

            self.tree.heading(column, text=headings[column])
            self.tree.column(
                column,
                width=260 if column == "extra" else 130,
                anchor=anchor,
                stretch=(column == "extra"),
            )

        vertical_scroll = ttk.Scrollbar(
            table_frame,
            orient="vertical",
            command=self._on_vertical_scroll,
        )

        horizontal_scroll = ttk.Scrollbar(
            table_frame,
            orient="horizontal",
            command=self._on_horizontal_scroll,
        )

        self.tree.configure(
            yscrollcommand=partial(self._sync_vertical_scroll, vertical_scroll),
            xscrollcommand=partial(self._sync_horizontal_scroll, horizontal_scroll),
        )

        self.tree.bind("<Double-1>", self.open_details_window)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vertical_scroll.grid(row=0, column=1, sticky="ns")
        horizontal_scroll.grid(row=1, column=0, sticky="ew")

        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

    def _on_vertical_scroll(self, first: str, _last: str) -> None:
        self.tree.yview_moveto(float(first))

    def _on_horizontal_scroll(self, first: str, _last: str) -> None:
        self.tree.xview_moveto(float(first))

    def _sync_vertical_scroll(self, scrollbar: ttk.Scrollbar, first: str, _last: str) -> None:
        getattr(scrollbar, "set")(first, _last)

    def _sync_horizontal_scroll(self, scrollbar: ttk.Scrollbar, first: str, _last: str) -> None:
        getattr(scrollbar, "set")(first, _last)

    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title="Выберите папку с изображениями")
        if folder:
            self.folder.set(folder)

    def start_scan(self) -> None:
        folder = self.folder.get().strip()

        if not folder or not os.path.isdir(folder):
            messagebox.showerror("Ошибка", "Укажите существующую папку.")
            return

        worker = self.worker

        if worker is not None and worker.is_alive():
            messagebox.showwarning("Занято", "Сканирование уже выполняется.")
            return

        for item in self.tree.get_children():
            self.tree.delete(item)

        self.rows_by_item.clear()
        self.details_preview_images.clear()

        self.stop_event.clear()
        self.total_files = 0
        self.processed_files = 0
        self.progress.configure(value=0, maximum=100)
        self.status_label.configure(text="Поиск файлов...")

        new_worker = threading.Thread(
            target=self.scan_folder,
            args=(folder, self.recursive.get()),
            daemon=True,
        )

        self.worker = new_worker
        new_worker.start()

    def stop_scan(self) -> None:
        worker = self.worker

        if worker is not None and worker.is_alive():
            self.stop_event.set()
            self.status_label.configure(text="Остановка...")

    def scan_folder(self, folder: str, recursive: bool) -> None:
        files: list[str] = []

        if recursive:
            for root, _dirs, names in os.walk(folder):
                if self.stop_event.is_set():
                    break

                for name in names:
                    extension = os.path.splitext(name)[1].lower()
                    if extension in SUPPORTED_EXTENSIONS:
                        files.append(os.path.join(root, name))
        else:
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                extension = os.path.splitext(name)[1].lower()

                if os.path.isfile(path) and extension in SUPPORTED_EXTENSIONS:
                    files.append(path)

        self.total_files = len(files)
        self.result_queue.put(("total", self.total_files))

        for path in files:
            if self.stop_event.is_set():
                self.result_queue.put(("stopped", None))
                return

            row = collect_file_info(path)
            row["file_path"] = path

            self.result_queue.put(("row", row))

            self.processed_files += 1
            self.result_queue.put(("progress", self.processed_files))

        self.result_queue.put(("done", None))

    def process_queue(self) -> None:
        try:
            while True:
                kind, value = self.result_queue.get_nowait()

                if kind == "total":
                    if isinstance(value, int) and value > 0:
                        self.status_label.configure(text=f"Найдено файлов: {value}")
                    else:
                        self.status_label.configure(text="Подходящие файлы не найдены")

                elif kind == "row" and isinstance(value, dict):
                    self.append_row(value)

                elif kind == "progress" and isinstance(value, int):
                    if self.total_files:
                        percent = value / self.total_files * 100
                        self.progress.configure(value=percent)

                    self.status_label.configure(
                        text=f"Обработано {value} из {self.total_files}"
                    )

                elif kind == "stopped":
                    self.status_label.configure(text="Сканирование остановлено")

                elif kind == "done":
                    self.progress.configure(value=100)
                    self.status_label.configure(
                        text=f"Готово. Обработано файлов: {self.processed_files}"
                    )

        except queue.Empty:
            pass

        self.after(100, partial(self.process_queue))

    def append_row(self, row: ImageRow) -> None:
        values = [
            str(row.get(key, "") if row.get(key, "") is not None else "")
            for key in (
                "file_name", "file_size", "width", "height",
                "dpi_x", "dpi_y", "color_depth", "compression",
                "extra", "status",
            )
        ]

        item_id = self.tree.insert("", "end", values=values)
        self.rows_by_item[item_id] = row

    def open_details_window(self, event: Any) -> None:
        item_id = self.tree.focus()

        if not item_id or item_id not in self.rows_by_item:
            return

        row = self.rows_by_item[item_id]
        file_path = str(row.get("file_path", ""))

        details_window = tk.Toplevel(self)
        details_window.title(f"Информация: {row.get('file_name', '')}")
        details_window.geometry("760x700")
        details_window.transient(self)
        details_window.grab_set()

        main_frame = ttk.Frame(details_window, padding=16)
        main_frame.pack(fill="both", expand=True)

        preview_frame = ttk.Frame(main_frame)
        preview_frame.pack(fill="x", pady=(0, 12))

        preview_label = ttk.Label(
            preview_frame,
            text="Загрузка...",
            width=16,
            anchor="center",
            relief="solid",
            padding=10,
        )
        preview_label.pack(side="left", padx=(0, 16))

        self.load_details_preview(preview_label, file_path)

        title_label = ttk.Label(
            main_frame,
            text=str(row.get("file_name", "")),
            font=("Segoe UI", 12, "bold"),
            wraplength=680,
            justify="left",
        )
        title_label.pack(fill="x", pady=(0, 12))

        dpi_frame = ttk.LabelFrame(
            main_frame,
            text="Расчёт DPI по физическому размеру",
            padding=10,
        )
        dpi_frame.pack(fill="x", pady=(0, 12))

        width_value = row.get("width")
        height_value = row.get("height")

        if not isinstance(width_value, int) or not isinstance(height_value, int):
            ttk.Label(
                dpi_frame,
                text="Невозможно рассчитать DPI: неизвестны размеры изображения.",
            ).pack(fill="x")

        else:
            physical_width_var = tk.StringVar(value="10")
            physical_height_var = tk.StringVar(value="7.5")
            unit_var = tk.StringVar(value="см")

            ttk.Label(dpi_frame, text="Физическая ширина:").grid(
                row=0, column=0, sticky="w", padx=(0, 6), pady=4
            )

            ttk.Entry(
                dpi_frame,
                textvariable=physical_width_var,
                width=10,
            ).grid(row=0, column=1, sticky="w", padx=(0, 12))

            ttk.Label(dpi_frame, text="Физическая высота:").grid(
                row=0, column=2, sticky="w", padx=(0, 6), pady=4
            )

            ttk.Entry(
                dpi_frame,
                textvariable=physical_height_var,
                width=10,
            ).grid(row=0, column=3, sticky="w", padx=(0, 12))

            ttk.Label(dpi_frame, text="Единицы:").grid(
                row=0, column=4, sticky="w", padx=(0, 6)
            )

            ttk.Combobox(
                dpi_frame,
                textvariable=unit_var,
                values=("мм", "см", "дюймы"),
                state="readonly",
                width=8,
            ).grid(row=0, column=5, sticky="w", padx=(0, 12))

            result_label = ttk.Label(
                dpi_frame,
                text="DPI: не рассчитано",
                font=("Segoe UI", 10, "bold"),
            )
            result_label.grid(row=1, column=0, columnspan=6, sticky="w", pady=(8, 0))

            def calculate_dpi_values() -> None:
                try:
                    physical_width = float(
                        physical_width_var.get().replace(",", ".")
                    )
                    physical_height = float(
                        physical_height_var.get().replace(",", ".")
                    )
                except ValueError:
                    result_label.configure(
                        text="DPI: введены некорректные размеры"
                    )
                    return

                calculated_dpi_x = calculate_dpi(
                    width_value,
                    physical_width,
                    unit_var.get(),
                )

                calculated_dpi_y = calculate_dpi(
                    height_value,
                    physical_height,
                    unit_var.get(),
                )

                if calculated_dpi_x is None or calculated_dpi_y is None:
                    result_label.configure(
                        text="DPI: не удалось рассчитать"
                    )
                    return

                result_label.configure(
                    text=(
                        f"DPI: {format_dpi(calculated_dpi_x)} × "
                        f"{format_dpi(calculated_dpi_y)}"
                    )
                )

            ttk.Button(
                dpi_frame,
                text="Рассчитать DPI",
                command=calculate_dpi_values,
            ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(8, 0))

        fields: tuple[tuple[str, str], ...] = (
            ("Полный путь", "file_path"),
            ("Имя файла", "file_name"),
            ("Размер файла", "file_size"),
            ("Ширина", "width"),
            ("Высота", "height"),
            ("DPI по X", "dpi_x"),
            ("DPI по Y", "dpi_y"),
            ("Глубина цвета", "color_depth"),
            ("Сжатие", "compression"),
            ("Дополнительные данные", "extra"),
            ("Статус", "status"),
        )

        for field_name, field_key in fields:
            value = row.get(field_key, "")

            if value is None or value == "":
                value = "Не указано"

            field_frame = ttk.Frame(main_frame)
            field_frame.pack(fill="x", pady=4)

            name_label = ttk.Label(
                field_frame,
                text=f"{field_name}:",
                font=("Segoe UI", 10, "bold"),
                width=24,
                anchor="nw",
            )
            name_label.pack(side="left", fill="x")

            value_label = ttk.Label(
                field_frame,
                text=str(value),
                wraplength=460,
                justify="left",
                anchor="nw",
            )
            value_label.pack(side="left", fill="x", expand=True)

        close_button = ttk.Button(
            main_frame,
            text="Закрыть",
            command=details_window.destroy,
        )
        close_button.pack(pady=(16, 0))

    def load_details_preview(
        self,
        preview_label: ttk.Label,
        file_path: str,
    ) -> None:
        if not file_path or not os.path.isfile(file_path):
            preview_label.configure(
                text="Файл\nне найден",
                font=("Segoe UI", 10),
            )
            return

        try:
            with Image.open(file_path) as image:
                image.thumbnail(
                    (128, 128),
                    Image.Resampling.LANCZOS,
                )

                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGBA")

                photo = ImageTk.PhotoImage(image)

                self.details_preview_images[file_path] = photo

                preview_label.configure(
                    image=photo,
                    text="",
                    width=140,
                    padding=0,
                )
                preview_label.image = photo

        except Exception:
            preview_label.configure(
                text="Просмотр\nнедоступен",
                font=("Segoe UI", 10),
            )


if __name__ == "__main__":
    app = ImageInfoApp()
    app.mainloop()
