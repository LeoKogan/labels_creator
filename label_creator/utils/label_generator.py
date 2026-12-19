import os
import json
import qrcode
import frappe
from datetime import datetime
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph

# Lazy import for barcode module - only imported when needed
# This prevents the entire module from failing if barcode is not installed
try:
    import barcode
    from barcode.writer import ImageWriter
    HAS_BARCODE = True
except ImportError:
    HAS_BARCODE = False
    frappe.log_error(
        "python-barcode module is not installed. Only QR codes will be available.\n\n"
        "To install: bench pip install python-barcode",
        "Barcode Module Not Found"
    )


def get_currency_info(currency_code):
    """
    Get currency information from ERPNext Currency doctype
    Returns dict with symbol, symbol_on_right, and number_format
    """
    try:
        if currency_code and frappe.db.exists("Currency", currency_code):
            currency = frappe.get_doc("Currency", currency_code)
            return {
                'symbol': currency.symbol or '$',
                'symbol_on_right': currency.symbol_on_right or 0,
                'number_format': currency.number_format or '#,##0.00'
            }
    except Exception as e:
        frappe.log_error(f"Error fetching currency {currency_code}: {str(e)}", "Currency Fetch Error")

    # Default to USD format
    return {
        'symbol': '$',
        'symbol_on_right': 0,
        'number_format': '#,##0.00'
    }


def format_price(price, currency_info):
    """
    Format price with currency symbol based on currency settings
    """
    symbol = currency_info.get('symbol', '$')
    symbol_on_right = currency_info.get('symbol_on_right', 0)

    # Format the price as a float with 2 decimal places
    formatted_price = f"{float(price):.2f}"

    # Place symbol based on symbol_on_right setting
    if symbol_on_right:
        return f"{formatted_price}{symbol}"
    else:
        return f"{symbol}{formatted_price}"


def build_config_from_label_type(label_type_doc):
    """
    Build a complete configuration dictionary from a Label Type document
    This ensures consistency between preview and label generation
    """
    return {
        "label_width": label_type_doc.label_width,
        "label_height": label_type_doc.label_height,
        "label_orientation": label_type_doc.label_orientation or "portrait",
        "offset_input_mode": label_type_doc.get("offset_input_mode") or "Percentage",
        "barcode_type": label_type_doc.get("barcode_type") or "QR Code",
        "qrcode_x_offset": label_type_doc.qrcode_x_offset or 0,
        "qrcode_y_offset": label_type_doc.qrcode_y_offset or 0,
        "qrcode_x_offset_pct": label_type_doc.get("qrcode_x_offset_pct") or 0,
        "qrcode_y_offset_pct": label_type_doc.get("qrcode_y_offset_pct") or 0,
        "qrcode_size_inch": label_type_doc.get("qrcode_size_inch") or None,
        "qrcode_size_pct": label_type_doc.get("qrcode_size_pct") or None,
        "sku_x_offset": label_type_doc.sku_x_offset or 0,
        "sku_y_offset": label_type_doc.sku_y_offset or 0,
        "sku_x_offset_pct": label_type_doc.get("sku_x_offset_pct") or 0,
        "sku_y_offset_pct": label_type_doc.get("sku_y_offset_pct") or 0,
        "sku_font_type": label_type_doc.get("sku_font_type") or "Helvetica",
        "sku_font_size": label_type_doc.get("sku_font_size") or 7,
        "sku_max_word_length": label_type_doc.get("sku_max_word_length") or 9,
        "sku_text_align": label_type_doc.get("sku_text_align") or "Centre",
        "product_name_x_offset": label_type_doc.get("product_name_x_offset") or 0,
        "product_name_y_offset": label_type_doc.get("product_name_y_offset") or 0,
        "product_name_x_offset_pct": label_type_doc.get("product_name_x_offset_pct") or 0,
        "product_name_y_offset_pct": label_type_doc.get("product_name_y_offset_pct") or 0,
        "product_name_font_type": label_type_doc.get("product_name_font_type") or "Helvetica",
        "product_name_font_size": label_type_doc.get("product_name_font_size") or 6,
        "product_name_max_word_length": label_type_doc.get("product_name_max_word_length") or 9,
        "product_name_text_align": label_type_doc.get("product_name_text_align") or "Left",
        "currency": label_type_doc.get("currency") or "CAD",
        "price_x_offset": label_type_doc.price_x_offset or 0,
        "price_y_offset": label_type_doc.price_y_offset or 0,
        "price_x_offset_pct": label_type_doc.get("price_x_offset_pct") or 0,
        "price_y_offset_pct": label_type_doc.get("price_y_offset_pct") or 0,
        "price_rotation": label_type_doc.price_rotation or 0,
        "price_font_type": label_type_doc.get("price_font_type") or "Helvetica-Bold",
        "price_font_size": label_type_doc.get("price_font_size") or 8,
        "price_text_align": label_type_doc.get("price_text_align") or "Left",
        "show_qr_code": label_type_doc.get("show_qr_code", 1),
        "show_sku": label_type_doc.get("show_sku", 1),
        "show_product_name": label_type_doc.show_product_name or 0,
        "show_price": label_type_doc.get("show_price", 1)
    }


def get_label_dimensions():
    """Load label dimensions from Label Type DocType"""
    try:
        # Get all Label Type documents
        label_types_list = frappe.get_all(
            "Label Type",
            fields=["*"],
            order_by="label_type_name"
        )

        # Convert to dictionary format for compatibility
        data = {}
        for lt in label_types_list:
            data[lt.label_type_name] = {
                "name": lt.display_name,
                "label_width": lt.label_width,
                "label_height": lt.label_height,
                "labels_per_row": lt.labels_per_row,
                "labels_per_column": lt.labels_per_column,
                "label_orientation": lt.label_orientation or "portrait",
                "page_width_inch": lt.page_width_inch,
                "page_height_inch": lt.page_height_inch,
                "margin_top": lt.margin_top or 0,
                "margin_bottom": lt.margin_bottom or 0,
                "margin_left": lt.margin_left or 0,
                "margin_right": lt.margin_right or 0,
                "offset_input_mode": lt.get("offset_input_mode") or "Percentage",
                "barcode_type": lt.get("barcode_type") or "QR Code",
                "show_qr_code": lt.get("show_qr_code", 1),
                "qrcode_x_offset": lt.qrcode_x_offset or 0,
                "qrcode_y_offset": lt.qrcode_y_offset or 0,
                "qrcode_x_offset_pct": lt.get("qrcode_x_offset_pct") or 0,
                "qrcode_y_offset_pct": lt.get("qrcode_y_offset_pct") or 0,
                "qrcode_size_inch": lt.get("qrcode_size_inch") or None,
                "qrcode_size_pct": lt.get("qrcode_size_pct") or None,
                "show_sku": lt.get("show_sku", 1),
                "sku_sample": lt.get("sku_sample") or "SAM-PLE-SKU",
                "sku_x_offset": lt.sku_x_offset or 0,
                "sku_y_offset": lt.sku_y_offset or 0,
                "sku_font_type": lt.get("sku_font_type") or "Helvetica",
                "sku_font_size": lt.get("sku_font_size") or 7,
                "sku_max_word_length": lt.get("sku_max_word_length") or 9,
                "sku_text_align": lt.get("sku_text_align") or "Centre",
                "show_product_name": lt.get("show_product_name", 0),
                "product_name_sample": lt.get("product_name_sample") or "Sample Product Name",
                "product_name_x_offset": lt.get("product_name_x_offset") or 0,
                "product_name_y_offset": lt.get("product_name_y_offset") or 0,
                "product_name_font_type": lt.get("product_name_font_type") or "Helvetica",
                "product_name_font_size": lt.get("product_name_font_size") or 6,
                "product_name_max_word_length": lt.get("product_name_max_word_length") or 9,
                "product_name_text_align": lt.get("product_name_text_align") or "Left",
                "show_price": lt.get("show_price", 1),
                "price_sample": lt.get("price_sample") or 29.99,
                "currency": lt.get("currency") or "CAD",
                "price_x_offset": lt.price_x_offset or 0,
                "price_y_offset": lt.price_y_offset or 0,
                "price_rotation": lt.price_rotation or 0,
                "price_font_type": lt.get("price_font_type") or "Helvetica-Bold",
                "price_font_size": lt.get("price_font_size") or 10,
                "price_text_align": lt.get("price_text_align") or "Left",
                "file_name": lt.file_name or "labels"
            }
        return data
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Load Label Dimensions Error")
        raise


def get_or_create_barcode(sku, barcode_dir, barcode_type="QR Code"):
    """
    Retrieve (or generate) the barcode/QR code image for a given SKU.
    Supports: QR Code, Code 39, Code 128, EAN-13, EAN-8, UPC-A

    If python-barcode module is not installed, falls back to QR Code.
    """
    # Check if barcode module is available for non-QR code types
    if not HAS_BARCODE and barcode_type != "QR Code":
        frappe.msgprint(
            f"python-barcode module is not installed. Falling back to QR Code instead of {barcode_type}.<br><br>"
            "To enable other barcode types, run: <code>bench pip install python-barcode</code>",
            title="Barcode Module Not Available",
            indicator="orange"
        )
        barcode_type = "QR Code"  # Fallback to QR Code

    # Sanitize SKU for filename
    safe_sku = "".join(c if c.isalnum() or c in "-_" else "_" for c in sku)
    barcode_filename = f"{safe_sku}_{barcode_type.replace(' ', '_').replace('-', '_')}.png"
    barcode_path = os.path.join(barcode_dir, barcode_filename)

    if os.path.exists(barcode_path):
        return barcode_path

    try:
        if barcode_type == "QR Code":
            # Generate QR Code
            qr = qrcode.QRCode(box_size=10, border=1)
            qr.add_data(sku)
            qr.make(fit=True)
            qr_img = qr.make_image(fill_color="black", back_color="white")
            qr_img.save(barcode_path)
        elif barcode_type == "Code 39":
            # Generate Code 39 barcode
            code39 = barcode.get_barcode_class('code39')
            barcode_img = code39(sku, writer=ImageWriter())
            barcode_img.save(barcode_path.replace('.png', ''))  # Library adds .png automatically
        elif barcode_type == "Code 128":
            # Generate Code 128 barcode
            code128 = barcode.get_barcode_class('code128')
            barcode_img = code128(sku, writer=ImageWriter())
            barcode_img.save(barcode_path.replace('.png', ''))
        elif barcode_type == "EAN-13":
            # EAN-13 requires exactly 12 digits (13th is checksum)
            # Pad or truncate SKU to 12 digits
            ean_sku = ''.join(filter(str.isdigit, sku))[:12].zfill(12)
            ean13 = barcode.get_barcode_class('ean13')
            barcode_img = ean13(ean_sku, writer=ImageWriter())
            barcode_img.save(barcode_path.replace('.png', ''))
        elif barcode_type == "EAN-8":
            # EAN-8 requires exactly 7 digits (8th is checksum)
            ean_sku = ''.join(filter(str.isdigit, sku))[:7].zfill(7)
            ean8 = barcode.get_barcode_class('ean8')
            barcode_img = ean8(ean_sku, writer=ImageWriter())
            barcode_img.save(barcode_path.replace('.png', ''))
        elif barcode_type == "UPC-A":
            # UPC-A requires exactly 11 digits (12th is checksum)
            upc_sku = ''.join(filter(str.isdigit, sku))[:11].zfill(11)
            upca = barcode.get_barcode_class('upca')
            barcode_img = upca(upc_sku, writer=ImageWriter())
            barcode_img.save(barcode_path.replace('.png', ''))
        else:
            # Fallback to QR Code
            qr = qrcode.QRCode(box_size=10, border=1)
            qr.add_data(sku)
            qr.make(fit=True)
            qr_img = qr.make_image(fill_color="black", back_color="white")
            qr_img.save(barcode_path)
    except Exception as e:
        # On error, fallback to QR Code
        frappe.log_error(f"Error generating {barcode_type} for {sku}: {str(e)}", "Barcode Generation Error")
        qr = qrcode.QRCode(box_size=10, border=1)
        qr.add_data(sku)
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="black", back_color="white")
        qr_img.save(barcode_path)

    return barcode_path


# Keep old function for backwards compatibility
def get_or_create_qr(sku, qr_dir):
    """
    Backwards compatibility wrapper for get_or_create_barcode
    """
    return get_or_create_barcode(sku, qr_dir, "QR Code")


def wrap_text(c, text, font_name, font_size, max_width_pts, max_word_length=None):
    """
    Wrap text to fit within max_width_pts.
    Returns a list of text lines.

    Priority order:
    1. Try to fit whole words within max_width_pts (don't break on hyphens or spaces yet)
    2. If word doesn't fit, break on hyphens
    3. If max_word_length is set and any part exceeds it, split at character boundaries

    This ensures Max Word Length takes precedence before breaking on hyphens or spaces.
    """
    import re

    # Split on spaces first
    words = text.split()
    lines = []
    current_line = ""

    for word in words:
        # PRIORITY 1: Try to fit the whole word first (including hyphens)
        test_line = current_line + (" " if current_line else "") + word
        test_width = c.stringWidth(test_line, font_name, font_size)

        if test_width <= max_width_pts:
            # Word fits, add it
            current_line = test_line
        else:
            # Word doesn't fit within available width
            if current_line:
                lines.append(current_line)
                current_line = ""

            # The word may still fit on a line of its own - only split it if not
            if c.stringWidth(word, font_name, font_size) <= max_width_pts:
                current_line = word
                continue

            # PRIORITY 2: Check if word has hyphens - break on hyphens if needed
            if '-' in word:
                # Split on hyphens: "ABC-DEF-GHI" -> ["ABC-", "DEF-", "GHI"]
                parts = word.split('-')
                hyphen_parts = [p + '-' for p in parts[:-1]] + [parts[-1]]

                # PRIORITY 3: If max_word_length is set, check each part and split if needed
                if max_word_length:
                    final_parts = []
                    for part in hyphen_parts:
                        core = part.rstrip('-')
                        if len(core) > max_word_length:
                            # Split this part at character boundaries, keeping
                            # its trailing hyphen on the last piece
                            for i in range(0, len(core), max_word_length):
                                final_parts.append(core[i:i+max_word_length])
                            final_parts[-1] += part[len(core):]
                        else:
                            final_parts.append(part)
                    hyphen_parts = final_parts

                # Now try to fit parts on lines. Parts of the same word are
                # re-joined without a space ("ABC-" + "DEF" -> "ABC-DEF").
                for idx, part in enumerate(hyphen_parts):
                    sep = "" if idx > 0 and current_line else (" " if current_line else "")
                    test_line = current_line + sep + part
                    test_width = c.stringWidth(test_line, font_name, font_size)

                    if test_width <= max_width_pts:
                        current_line = test_line
                    else:
                        if current_line:
                            lines.append(current_line)
                        current_line = part
            else:
                # No hyphens in word
                # PRIORITY 3: If max_word_length is set and word is too long, split at character boundaries
                if max_word_length and len(word) > max_word_length:
                    word_chunks = [word[i:i+max_word_length] for i in range(0, len(word), max_word_length)]

                    for idx, chunk in enumerate(word_chunks):
                        # Pieces of the same word are re-joined without a space
                        sep = "" if idx > 0 and current_line else (" " if current_line else "")
                        test_line = current_line + sep + chunk
                        test_width = c.stringWidth(test_line, font_name, font_size)

                        if test_width <= max_width_pts:
                            current_line = test_line
                        else:
                            if current_line:
                                lines.append(current_line)
                            current_line = chunk
                else:
                    # Word doesn't fit and no way to split it, add it anyway
                    current_line = word

    if current_line:
        lines.append(current_line)

    return lines if lines else [text]


def draw_aligned_text(c, text, x, y, font_name, font_size, alignment="Left", available_width=None):
    """
    Draw text with specified alignment.

    Args:
        c: ReportLab canvas
        text: Text to draw
        x: X position (for Left alignment, this is the left edge; for Centre/Right, this is relative to available_width)
        y: Y position
        font_name: Font name
        font_size: Font size
        alignment: "Left", "Centre", or "Right"
        available_width: Available width for Centre/Right alignment (in points)
    """
    text_width = c.stringWidth(text, font_name, font_size)

    if alignment == "Centre":
        # Center the text within available width
        if available_width:
            draw_x = x + (available_width - text_width) / 2
        else:
            draw_x = x - text_width / 2
    elif alignment == "Right":
        # Right align the text within available width
        if available_width:
            draw_x = x + available_width - text_width
        else:
            draw_x = x - text_width
    else:  # Left alignment (default)
        draw_x = x

    c.drawString(draw_x, y, text)


def draw_rotated_text(c, text, center_x, center_y, angle, font_name="Helvetica-Bold", font_size=8):
    """
    Draw rotated text centered around (center_x, center_y).
    """
    c.saveState()
    c.translate(center_x, center_y)
    c.rotate(angle)
    c.setFont(font_name, font_size)
    text_width = c.stringWidth(text, font_name, font_size)
    c.drawString(-text_width/2, -font_size * 0.36, text)  # 0.36 = half Helvetica cap height
    c.restoreState()


# --- label layout ---------------------------------------------------------
#
# Offsets on a Label Type are positions measured from the label's top-left
# corner. They are treated as the *preferred* position of each element; the
# layout below then guarantees the printed result stays legible on the
# physical label:
#   * wrapped SKU / product name / price lines never overlap each other or
#     the QR code - a block that would collide is moved down below it;
#   * text never runs past the label edge into the neighbouring label -
#     if the content does not fit, all text is scaled down together (to no
#     less than MIN_FONT_SIZE) before falling back to splitting long words;
#   * "Centre" alignment is centred on the label, not on a box that is
#     shifted left by a hard-coded right margin.

# Largest side margin (points) kept between text and the label edge
TEXT_EDGE_MARGIN = 10
# Vertical gap (points) between stacked elements
TEXT_BLOCK_GAP = 1
# Text is never shrunk below this size when fitting it on the label
MIN_FONT_SIZE = 4.5
# A SKU may shrink to this fraction of its set size to stay on one line
SKU_MIN_SCALE = 0.75
LINE_SPACING = 1.2
# Helvetica glyph extents as a fraction of font size
CAP_HEIGHT = 0.72
DESCENT = 0.22


def _qr_size_pts(config, label_width_pts, label_height_pts, orientation):
    if orientation == "landscape":
        default = label_height_pts * 0.8  # 80% of label height
    else:
        default = min(label_width_pts, label_height_pts * 0.4)  # smaller of width or 40% height
    if config.get("offset_input_mode", "Percentage") == "Inches":
        size_inch = config.get("qrcode_size_inch")
        return size_inch * inch if size_inch else default
    size_pct = config.get("qrcode_size_pct")
    return (size_pct / 100.0) * label_width_pts if size_pct else default


def _side_margin(x_offset):
    # Mirror the left offset on the right (capped), so text placed near the
    # left edge gets a symmetric box and "Centre" is centred on the label.
    return min(max(x_offset, 0), TEXT_EDGE_MARGIN)


def _hard_wrap(c, lines, font_name, font_size, max_width):
    """Split any line still wider than max_width at character boundaries."""
    out = []
    for line in lines:
        while line and c.stringWidth(line, font_name, font_size) > max_width:
            cut = len(line) - 1
            while cut > 1 and c.stringWidth(line[:cut], font_name, font_size) > max_width:
                cut -= 1
            out.append(line[:cut])
            line = line[cut:]
        if line:
            out.append(line)
    return out


def _layout_blocks(c, blocks, label_width_pts, label_height_pts, obstacles, scale, hard_wrap=False):
    """
    Lay out text blocks at the given font scale.

    Coordinates here are label-local, measured down from the label's top edge.
    Returns (placed_blocks, fits).
    """
    placed = []
    occupied = list(obstacles)  # (left, right, top, bottom)
    fits = True

    for b in sorted(blocks, key=lambda blk: blk["top"]):
        size = b["size"] if b["size"] <= MIN_FONT_SIZE else max(b["size"] * scale, MIN_FONT_SIZE)
        left, right = b["left"], b["right"]
        width = max(right - left, 1)

        if b["wrap"]:
            lines = wrap_text(c, b["text"], b["font"], size, width, b["max_word_length"])
        else:
            lines = [b["text"]]
        if any(c.stringWidth(line, b["font"], size) > width + 0.01 for line in lines):
            if hard_wrap:
                # Last resort: split over-long words so they fit the width
                lines = _hard_wrap(c, lines, b["font"], size, width)
            else:
                fits = False
        max_lines = b.get("max_lines")
        if max_lines and len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = _with_ellipsis(c, lines[-1], b["font"], size, width)

        height = size + (len(lines) - 1) * size * LINE_SPACING + size * DESCENT
        top = b["top"]
        # Move below anything already placed that shares horizontal space
        moved = True
        while moved:
            moved = False
            for (o_left, o_right, o_top, o_bottom) in occupied:
                if left < o_right and right > o_left and top < o_bottom and top + height > o_top:
                    if top >= o_top:
                        top = o_bottom + TEXT_BLOCK_GAP
                        moved = True
                    else:
                        # This block starts above the obstacle but runs into it
                        fits = False
        if top + height > label_height_pts:
            fits = False

        placed.append(dict(b, lines=lines, size=size, top=top))
        occupied.append((left, right, top, top + height))

    return placed, fits


def _with_ellipsis(c, line, font_name, font_size, max_width):
    """Append an ellipsis to line, trimming characters until it fits max_width."""
    line = line.rstrip() + "\u2026"
    while len(line) > 1 and c.stringWidth(line, font_name, font_size) > max_width:
        line = line[:-2].rstrip() + "\u2026"
    return line


def draw_label(c, x, y, sku, name, price, label_width, label_height, config, qr_dir):
    """
    Draw a single label on the ReportLab canvas, with its top-left corner at (x, y).

    For landscape orientation the price is drawn centred on its offset point and
    rotated by the configured angle (typically on the far right edge).
    For portrait orientation the price is drawn as normal text below the SKU.
    """
    sku = (sku or "").upper()
    name = name or ""
    orientation = (config.get("label_orientation") or "portrait").lower()

    # Label dimensions: inches -> points (1 inch = 72 points)
    label_width_pts = label_width * 72
    label_height_pts = label_height * 72

    # Offsets are positive inches: X from the label's LEFT edge, Y from its TOP edge
    def offset(key):
        return (config.get(key) or 0) * 72

    currency_info = get_currency_info(config.get("currency", "CAD"))
    price_text = format_price(price, currency_info)
    price_font = config.get("price_font_type", "Helvetica-Bold")
    price_size = config.get("price_font_size", 10)
    show_price = config.get("show_price", True)

    obstacles = []

    # QR code / barcode
    if config.get("show_qr_code", True):
        qr_path = get_or_create_barcode(sku, qr_dir, config.get("barcode_type", "QR Code"))
        qr_size = _qr_size_pts(config, label_width_pts, label_height_pts, orientation)
        qr_left, qr_top = offset("qrcode_x_offset"), offset("qrcode_y_offset")
        # drawImage takes the bottom-left corner
        c.drawImage(qr_path, x + qr_left, y - qr_top - qr_size, width=qr_size, height=qr_size,
                    preserveAspectRatio=True, mask="auto")
        obstacles.append((qr_left, qr_left + qr_size, qr_top, qr_top + qr_size))

    # Landscape: the price is anchored (usually rotated on the right edge) and
    # the text area stops before it.
    text_right_edge = label_width_pts
    anchored_price = None
    if show_price and orientation == "landscape":
        rotation = config.get("price_rotation", 90) or 0
        px, py = offset("price_x_offset"), offset("price_y_offset")
        if rotation % 180 != 0:
            # Rotated text runs vertically: it must fit the label height
            price_size = _fit_font_size(c, price_text, price_font, price_size, label_height_pts - 4)
            price_left = px - price_size * CAP_HEIGHT / 2 - 2
            if 0 < price_left < text_right_edge:
                text_right_edge = price_left
        else:
            price_size = _fit_font_size(c, price_text, price_font, price_size, label_width_pts)
        anchored_price = (px, py, rotation, price_size)

    blocks = []

    def add_text_block(prefix, text, default_font, default_size, default_align, other_prefix):
        left = offset(f"{prefix}_x_offset")
        top = offset(f"{prefix}_y_offset")
        right = text_right_edge - _side_margin(left)
        # If the other text block sits to the right on the same row (e.g. SKU
        # left, product name right on a narrow jewelry tag), stop before it.
        other_shown = config.get(f"show_{other_prefix}", other_prefix == "sku")
        other_left = offset(f"{other_prefix}_x_offset")
        size = config.get(f"{prefix}_font_size", default_size)
        if other_shown and other_left > left and abs(offset(f"{other_prefix}_y_offset") - top) < size * LINE_SPACING:
            right = min(right, other_left - 2)
        if prefix == "sku":
            # A SKU is a code: keep it on one line by shrinking it a little
            # (to no less than SKU_MIN_SCALE of its size) rather than
            # splitting it ("8SD-HIB-" / "01") on a narrow label.
            one_line = _fit_font_size(c, text, config.get("sku_font_type", default_font), size,
                                      max(right, left + 1) - left,
                                      min_size=max(size * SKU_MIN_SCALE, MIN_FONT_SIZE))
            if c.stringWidth(text, config.get("sku_font_type", default_font), one_line) <= max(right, left + 1) - left:
                size = one_line
        blocks.append(dict(
            kind=prefix, text=text, left=left, right=max(right, left + 1), top=top, wrap=True,
            font=config.get(f"{prefix}_font_type", default_font), size=size,
            max_word_length=config.get(f"{prefix}_max_word_length"),
            align=config.get(f"{prefix}_text_align", default_align),
        ))

    if config.get("show_sku", True):
        add_text_block("sku", sku, "Helvetica", 7, "Centre", "product_name")
    if config.get("show_product_name", False):
        add_text_block("product_name", name, "Helvetica", 6, "Left", "sku")
    if show_price and anchored_price is None:
        left = offset("price_x_offset")
        right = label_width_pts - _side_margin(left)
        blocks.append(dict(
            text=price_text, left=left, right=max(right, left + 1), top=offset("price_y_offset"), wrap=False,
            font=price_font, size=_fit_font_size(c, price_text, price_font, price_size, right - left),
            max_word_length=None, align=config.get("price_text_align") or "Left",
        ))

    # Shrink all text together until everything fits on the physical label
    placed, fits = _layout_blocks(c, blocks, label_width_pts, label_height_pts, obstacles, 1.0)
    scale = 1.0
    while not fits and scale > 0.3:
        scale -= 0.05
        placed, fits = _layout_blocks(c, blocks, label_width_pts, label_height_pts, obstacles, scale)
        if all(p["size"] <= MIN_FONT_SIZE for p in placed):
            break
    if not fits:
        placed, fits = _layout_blocks(c, blocks, label_width_pts, label_height_pts, obstacles, scale, hard_wrap=True)
    # Still too much text: shorten the product name (with an ellipsis) so the
    # SKU and price - the data the label is for - stay on the label.
    name_block = next((b for b in blocks if b.get("kind") == "product_name"), None)
    while not fits and name_block is not None:
        current = next(p for p in placed if p.get("kind") == "product_name")
        if len(current["lines"]) <= 1:
            break
        name_block["max_lines"] = len(current["lines"]) - 1
        placed, fits = _layout_blocks(c, blocks, label_width_pts, label_height_pts, obstacles, scale, hard_wrap=True)

    # Clip to the label so nothing can ever print onto a neighbouring label
    c.saveState()
    clip = c.beginPath()
    clip.rect(x, y - label_height_pts, label_width_pts, label_height_pts)
    c.clipPath(clip, stroke=0, fill=0)

    label_bottom = y - label_height_pts
    for p in placed:
        c.setFont(p["font"], p["size"])
        width = p["right"] - p["left"]
        lines = p["lines"]
        # Text that still cannot fit is truncated with an ellipsis rather than
        # printing a line cut in half by the label edge.
        visible = [i for i in range(len(lines))
                   if y - p["top"] - p["size"] - i * p["size"] * LINE_SPACING - p["size"] * DESCENT >= label_bottom - 0.5]
        if len(visible) < len(lines):
            if not visible:
                continue
            lines = lines[:len(visible)]
            lines[-1] = _with_ellipsis(c, lines[-1], p["font"], p["size"], width)
            frappe.log_error(
                f"Label text truncated to fit a {label_width}x{label_height} in label: {p['text']!r}",
                "Label Text Truncated"
            )
        for i, line in enumerate(lines):
            baseline = y - p["top"] - p["size"] - i * p["size"] * LINE_SPACING
            draw_aligned_text(c, line, x + p["left"], baseline, p["font"], p["size"], p["align"], width)

    if anchored_price:
        px, py, rotation, size = anchored_price
        draw_rotated_text(c, price_text, x + px, y - py, angle=rotation, font_name=price_font, font_size=size)

    c.restoreState()


def _fit_font_size(c, text, font_name, font_size, max_width, min_size=MIN_FONT_SIZE):
    """Largest font size <= font_size at which text fits max_width (never below min_size)."""
    size = font_size
    while size > min_size and c.stringWidth(text, font_name, size) > max_width:
        size -= 0.25
    return size


def create_labels_pdf(labels_data, label_type):
    """
    Generate a PDF with labels based on the specified label type and product data
    """
    try:
        LABEL_DIMENSIONS = get_label_dimensions()

        if label_type not in LABEL_DIMENSIONS:
            raise ValueError(f"Unsupported label type: {label_type}")

        config = LABEL_DIMENSIONS[label_type]
        label_width = config["label_width"]
        label_height = config["label_height"]
        labels_per_row = config["labels_per_row"]
        labels_per_column = config["labels_per_column"]
        margin_top = config["margin_top"] * 72
        margin_bottom = config["margin_bottom"] * 72
        margin_left = config["margin_left"] * 72
        margin_right = config["margin_right"] * 72
        file_name = config["file_name"]

        page_width_pts = config["page_width_inch"] * 72
        page_height_pts = config["page_height_inch"] * 72

        usable_width = page_width_pts - margin_left - margin_right
        usable_height = page_height_pts - margin_top - margin_bottom

        horizontal_spacing = (
            (usable_width - (labels_per_row * label_width * 72)) / (labels_per_row - 1)
            if labels_per_row > 1 else 0
        )
        vertical_spacing = (
            (usable_height - (labels_per_column * label_height * 72)) / (labels_per_column - 1)
            if labels_per_column > 1 else 0
        )

        # Get current date
        current_date = datetime.now().strftime('%Y%m%d')

        # Create output directory in site's public folder
        site_path = frappe.utils.get_site_path()
        output_dir = os.path.join(site_path, 'public', 'files', 'label_creator')
        os.makedirs(output_dir, exist_ok=True)

        output_path = os.path.join(output_dir, f"{current_date}_{file_name}.pdf")

        # QR codes directory
        qr_dir = os.path.join(site_path, 'public', 'files', 'label_creator', 'qr_codes')
        os.makedirs(qr_dir, exist_ok=True)

        # Create canvas
        c = canvas.Canvas(output_path, pagesize=(page_width_pts, page_height_pts))

        x_start = margin_left
        y_start = page_height_pts - margin_top
        x_offset = x_start
        y_offset = y_start
        label_count = 0

        for item in labels_data:
            sku = item["sku"]
            product = item["product"]
            price = item["display_price"]
            quantity = item["quantity"]

            for _ in range(quantity):
                if label_count > 0 and label_count % (labels_per_row * labels_per_column) == 0:
                    c.showPage()
                    x_offset = x_start
                    y_offset = y_start

                draw_label(c, x_offset, y_offset, sku, product, price,
                          label_width, label_height, config, qr_dir)

                x_offset += label_width * 72 + horizontal_spacing
                if (label_count + 1) % labels_per_row == 0:
                    x_offset = x_start
                    y_offset -= label_height * 72 + vertical_spacing

                label_count += 1

        c.save()
        return output_path

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Create Labels PDF Error")
        raise
