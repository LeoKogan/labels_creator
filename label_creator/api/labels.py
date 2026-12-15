import frappe
from frappe import _
import os
import csv
import json
import qrcode
from datetime import datetime
from reportlab.pdfgen import canvas
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph

@frappe.whitelist(allow_guest=False)
def upload_and_process(files_json):
    """
    Process uploaded CSV files and return product data
    """
    try:
        files_data = json.loads(files_json)
        aggregated_content = {}
        total_labels = 0
        skipped_rows = []  # Track rows that were skipped due to parsing errors

        for file_data in files_data:
            content = file_data.get('content', '')
            filename = file_data.get('filename', '')

            # Parse CSV content
            lines = content.strip().split('\n')
            if not lines:
                return {
                    "success": False,
                    "message": f"File '{filename}' is empty"
                }

            reader = csv.reader(lines)
            header = next(reader, None)

            if not header:
                return {
                    "success": False,
                    "message": f"File '{filename}' has no header row"
                }

            # Normalize header names (strip whitespace, lowercase)
            header_map = {col.strip().lower(): idx for idx, col in enumerate(header)}

            # Check for required fields
            # Format 1: product, sku, quantity, display_price
            format1_fields = {'product', 'sku', 'quantity', 'display_price'}
            # Format 2: name, sku, retail_price
            format2_fields = {'name', 'sku', 'retail_price'}

            has_format1 = format1_fields.issubset(header_map)
            has_format2 = format2_fields.issubset(header_map)

            if not has_format1 and not has_format2:
                # Neither format matches - provide helpful error message
                missing_from_format1 = format1_fields - set(header_map.keys())
                missing_from_format2 = format2_fields - set(header_map.keys())

                return {
                    "success": False,
                    "message": f"File '{filename}' is missing required columns.\n\n"
                               f"Expected Format 1 columns: product, sku, quantity, display_price\n"
                               f"Missing: {', '.join(missing_from_format1)}\n\n"
                               f"OR\n\n"
                               f"Expected Format 2 columns: name, sku, retail_price\n"
                               f"Missing: {', '.join(missing_from_format2)}\n\n"
                               f"Found columns: {', '.join(header_map.keys())}"
                }

            # Process File Type 1: product, sku, quantity, display_price
            if has_format1:
                row_number = 1  # Start after header
                for row in reader:
                    row_number += 1
                    try:
                        sku = row[header_map['sku']].strip().upper()
                        product = row[header_map['product']].strip()
                        display_price = "{:.2f}".format(float(row[header_map['display_price']]))
                        quantity = int(row[header_map['quantity']])

                        if not sku:  # Skip rows with empty SKU
                            skipped_rows.append(f"{filename}:row {row_number} - empty SKU")
                            continue

                        if sku not in aggregated_content:
                            aggregated_content[sku] = {
                                "sku": sku,
                                "product": product,
                                "display_price": display_price,
                                "quantity": 0
                            }
                        aggregated_content[sku]["quantity"] += quantity
                        total_labels += quantity
                    except ValueError as e:
                        skipped_rows.append(f"{filename}:row {row_number} - invalid value: {str(e)}")
                        continue
                    except IndexError as e:
                        skipped_rows.append(f"{filename}:row {row_number} - missing column")
                        continue

            # Process File Type 2: name, sku, retail_price
            elif has_format2:
                inventory_columns = [col for col in header_map.keys() if col.startswith('inventory_')]
                row_number = 1  # Start after header

                for row in reader:
                    row_number += 1
                    try:
                        sku = row[header_map['sku']].strip().upper()
                        product_name = row[header_map['name']].strip()
                        display_price = "{:.2f}".format(float(row[header_map['retail_price']]))
                        quantity = sum(
                            int(row[header_map[col]]) for col in inventory_columns
                            if col in header_map and row[header_map[col]].isdigit()
                        )

                        if not sku:  # Skip rows with empty SKU
                            skipped_rows.append(f"{filename}:row {row_number} - empty SKU")
                            continue

                        if sku not in aggregated_content:
                            aggregated_content[sku] = {
                                "sku": sku,
                                "product": product_name,
                                "display_price": display_price,
                                "quantity": 0
                            }
                        aggregated_content[sku]["quantity"] += quantity
                        total_labels += quantity
                    except ValueError as e:
                        skipped_rows.append(f"{filename}:row {row_number} - invalid value: {str(e)}")
                        continue
                    except IndexError:
                        skipped_rows.append(f"{filename}:row {row_number} - missing column")
                        continue

        if not aggregated_content:
            return {
                "success": False,
                "message": "No valid product data found in the uploaded file(s). Please check that your CSV contains valid data rows."
            }

        processed_content = list(aggregated_content.values())

        # Log skipped rows if any
        if skipped_rows:
            frappe.log_error(
                f"Skipped {len(skipped_rows)} rows during CSV processing:\n" + "\n".join(skipped_rows[:50]),
                "Label Creator - Skipped Rows"
            )

        return {
            "success": True,
            "processed_content": processed_content,
            "total_labels": total_labels,
            "skipped_rows_count": len(skipped_rows),
            "skipped_rows_sample": skipped_rows[:5] if skipped_rows else []  # Return first 5 for UI display
        }

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Label Creator Upload Error")
        return {
            "success": False,
            "message": str(e)
        }


@frappe.whitelist(allow_guest=False)
def generate_labels(label_type, processed_content_json):
    """
    Generate PDF labels and return file path
    """
    try:
        from label_creator.utils.label_generator import create_labels_pdf

        processed_content = json.loads(processed_content_json)

        # Generate PDF
        pdf_path = create_labels_pdf(processed_content, label_type)

        # Get filename
        filename = os.path.basename(pdf_path)

        # Create proper file URL for Frappe
        # Files in public/files are accessible via /files/
        file_url = f"/files/label_creator/{filename}"

        return {
            "success": True,
            "file_url": file_url,
            "filename": filename
        }

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Label Creator Generation Error")
        return {
            "success": False,
            "message": str(e)
        }


@frappe.whitelist(allow_guest=False)
def get_label_types():
    """
    Get available label types from DocType
    """
    try:
        # Get all Label Type documents
        label_types_list = frappe.get_all(
            "Label Type",
            fields=["*"],
            order_by="label_type_name"
        )

        # Convert to dictionary format for compatibility
        label_types = {}
        for lt in label_types_list:
            label_types[lt.label_type_name] = {
                "name": lt.display_name,
                "offset_input_mode": lt.get("offset_input_mode") or "Percentage",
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
                "barcode_type": lt.get("barcode_type") or "QR Code",
                "qrcode_x_offset": lt.qrcode_x_offset or 0,
                "qrcode_y_offset": lt.qrcode_y_offset or 0,
                "qrcode_x_offset_pct": lt.get("qrcode_x_offset_pct") or 0,
                "qrcode_y_offset_pct": lt.get("qrcode_y_offset_pct") or 0,
                "qrcode_size_inch": lt.get("qrcode_size_inch") or None,
                "qrcode_size_pct": lt.get("qrcode_size_pct") or None,
                "sku_sample": lt.get("sku_sample") or "SAM-PLE-SKU",
                "sku_x_offset": lt.sku_x_offset or 0,
                "sku_y_offset": lt.sku_y_offset or 0,
                "sku_font_type": lt.get("sku_font_type") or "Helvetica",
                "sku_font_size": lt.get("sku_font_size") or 7,
                "sku_max_word_length": lt.get("sku_max_word_length") or 9,
                "sku_text_align": lt.get("sku_text_align") or "Centre",
                "product_name_sample": lt.get("product_name_sample") or "Sample Product Name",
                "product_name_x_offset": lt.get("product_name_x_offset") or 0,
                "product_name_y_offset": lt.get("product_name_y_offset") or 0,
                "product_name_font_type": lt.get("product_name_font_type") or "Helvetica",
                "product_name_font_size": lt.get("product_name_font_size") or 6,
                "product_name_max_word_length": lt.get("product_name_max_word_length") or 9,
                "product_name_text_align": lt.get("product_name_text_align") or "Left",
                "price_sample": lt.get("price_sample") or 29.99,
                "currency": lt.get("currency") or "CAD",
                "price_x_offset": lt.price_x_offset or 0,
                "price_y_offset": lt.price_y_offset or 0,
                "price_rotation": lt.price_rotation or 0,
                "price_font_type": lt.get("price_font_type") or "Helvetica-Bold",
                "price_font_size": lt.get("price_font_size") or 8,
                "price_text_align": lt.get("price_text_align") or "Left",
                "show_qr_code": lt.get("show_qr_code", 1),
                "show_sku": lt.get("show_sku", 1),
                "show_product_name": lt.show_product_name or 0,
                "show_price": lt.get("show_price", 1),
                "file_name": lt.file_name or "labels"
            }

        return {
            "success": True,
            "label_types": label_types
        }

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Label Creator Get Types Error")
        return {
            "success": False,
            "message": str(e)
        }


@frappe.whitelist(allow_guest=False)
def preview_single_label(label_type, sku, product_name, price):
    """
    Generate a preview image of a single label for a specific product
    Used for showing individual product label previews in the Label Creator UI
    Uses the same draw_label function as actual label generation
    """
    try:
        import io
        import base64
        from label_creator.utils.label_generator import draw_label, build_config_from_label_type
        from reportlab.lib.units import inch

        # Try to import PyMuPDF for PDF to image conversion
        try:
            import fitz  # PyMuPDF
            has_pymupdf = True
        except ImportError:
            has_pymupdf = False

        # Get label type configuration using shared function
        label_type_doc = frappe.get_doc("Label Type", label_type)
        config = build_config_from_label_type(label_type_doc)

        # Get label dimensions
        label_width_inch = config.get('label_width', 1)
        label_height_inch = config.get('label_height', 1)

        # Convert to points for ReportLab canvas
        label_width = label_width_inch * inch
        label_height = label_height_inch * inch

        # Create a temporary directory for QR codes
        qr_dir = frappe.get_site_path('public', 'files', 'label_creator', 'qr_codes')
        os.makedirs(qr_dir, exist_ok=True)

        # Create canvas in memory with just the label size
        buffer = io.BytesIO()
        c = canvas.Canvas(buffer, pagesize=(label_width, label_height))

        # Draw the label at (0, label_height) - top-left corner
        try:
            draw_label(
                c,
                0,  # x position
                label_height,  # y position (top of label)
                sku,
                product_name,
                str(price),
                label_width_inch,
                label_height_inch,
                config,
                qr_dir
            )
        except Exception as label_error:
            frappe.log_error(f"Error drawing single label: {str(label_error)}\n{frappe.get_traceback()}", "Single Label Draw Error")
            return {
                "success": False,
                "message": f"Error drawing label: {str(label_error)}"
            }

        c.save()

        # Get the PDF data
        pdf_data = buffer.getvalue()
        buffer.close()

        # Convert PDF to image if PyMuPDF is available
        if has_pymupdf:
            try:
                # Open PDF from bytes
                pdf_document = fitz.open(stream=pdf_data, filetype="pdf")
                page = pdf_document[0]  # Get first page

                # Use high zoom for small labels to ensure clarity
                zoom_factor = 4

                # Render page to image
                mat = fitz.Matrix(zoom_factor, zoom_factor)
                pix = page.get_pixmap(matrix=mat)

                # Convert to PNG
                img_data = pix.tobytes("png")
                pdf_document.close()

                # Convert to base64
                img_base64 = base64.b64encode(img_data).decode('utf-8')

                return {
                    "success": True,
                    "image_data": img_base64,
                    "image_type": "png"
                }
            except Exception as conv_error:
                frappe.log_error(f"PDF to image conversion error: {str(conv_error)}\n{frappe.get_traceback()}", "Single Label Preview Conversion Error")
                # Fall back to PDF
                pdf_base64 = base64.b64encode(pdf_data).decode('utf-8')
                return {
                    "success": True,
                    "pdf_data": pdf_base64,
                    "image_type": "pdf"
                }
        else:
            # Fallback to PDF if conversion library not available
            pdf_base64 = base64.b64encode(pdf_data).decode('utf-8')
            return {
                "success": True,
                "pdf_data": pdf_base64,
                "image_type": "pdf"
            }

    except Exception as e:
        error_traceback = frappe.get_traceback()
        frappe.log_error(error_traceback, "Single Label Preview Error")
        return {
            "success": False,
            "message": f"Error: {str(e)}",
            "traceback": error_traceback if frappe.conf.developer_mode else None
        }


@frappe.whitelist(allow_guest=False)
def preview_label(label_type_name=None, label_type_config_json=None):
    """
    Generate a preview image of label page based on Label Type
    Can accept either label_type_name OR label_type_config_json for backwards compatibility
    Uses the same draw_label function as actual label generation
    """
    try:
        import io
        import base64
        from label_creator.utils.label_generator import draw_label, build_config_from_label_type
        from reportlab.lib.units import inch

        # Try to import PyMuPDF for PDF to image conversion
        try:
            import fitz  # PyMuPDF
            has_pymupdf = True
        except ImportError:
            has_pymupdf = False

        # Get configuration using shared builder if label_type_name provided
        if label_type_name:
            label_type_doc = frappe.get_doc("Label Type", label_type_name)
            config = build_config_from_label_type(label_type_doc)
            # Add page layout fields
            config['labels_per_row'] = label_type_doc.labels_per_row
            config['labels_per_column'] = label_type_doc.labels_per_column
            config['page_width_inch'] = label_type_doc.page_width_inch
            config['page_height_inch'] = label_type_doc.page_height_inch
            config['margin_top'] = label_type_doc.margin_top or 0
            config['margin_bottom'] = label_type_doc.margin_bottom or 0
            config['margin_left'] = label_type_doc.margin_left or 0
            config['margin_right'] = label_type_doc.margin_right or 0
            # Get sample data
            sample_data = {
                'sku': label_type_doc.get('sku_sample') or 'SAM-PLE-SKU',
                'product': label_type_doc.get('product_name_sample') or 'Sample Product Name',
                'display_price': str(label_type_doc.get('price_sample') or 29.99)
            }
        else:
            # Backwards compatibility: parse JSON config
            config = json.loads(label_type_config_json)
            sample_data = {
                'sku': config.get('sku_sample', 'SAM-PLE-SKU'),
                'product': config.get('product_name_sample', 'Sample Product Name'),
                'display_price': str(config.get('price_sample', 29.99))
            }

        # Get page and label dimensions
        page_width_inch = config.get('page_width_inch', 8.5)
        page_height_inch = config.get('page_height_inch', 11)
        label_width_inch = config.get('label_width', 1)
        label_height_inch = config.get('label_height', 1)
        labels_per_row = config.get('labels_per_row', 3)
        labels_per_column = config.get('labels_per_column', 10)

        # Convert to points for ReportLab canvas
        page_width = page_width_inch * inch
        page_height = page_height_inch * inch
        label_width = label_width_inch * inch
        label_height = label_height_inch * inch

        margin_top = config.get('margin_top', 0.5) * inch
        margin_bottom = config.get('margin_bottom', 0.5) * inch
        margin_left = config.get('margin_left', 0.1875) * inch
        margin_right = config.get('margin_right', 0.1875) * inch

        # Create a temporary directory for QR codes
        qr_dir = frappe.get_site_path('public', 'files', 'label_creator', 'qr_codes')
        os.makedirs(qr_dir, exist_ok=True)

        # Create canvas in memory with full page size
        buffer = io.BytesIO()
        c = canvas.Canvas(buffer, pagesize=(page_width, page_height))

        # Draw a border for debugging
        c.setStrokeColorRGB(0.8, 0.8, 0.8)
        c.rect(margin_left, margin_bottom,
               page_width - margin_left - margin_right,
               page_height - margin_top - margin_bottom)

        # Draw all labels on the page
        labels_drawn = 0
        for row in range(labels_per_column):
            for col in range(labels_per_row):
                x = margin_left + (col * label_width)
                # Calculate TOP-LEFT corner for draw_label (it draws downward from this point)
                y_top = page_height - margin_top - (row * label_height)
                # Calculate BOTTOM-LEFT corner for rect (ReportLab's rect uses bottom-left)
                y_bottom = y_top - label_height

                # Draw label border for visual reference
                c.setStrokeColorRGB(0.7, 0.7, 0.7)  # Gray border
                c.setLineWidth(0.5)
                c.rect(x, y_bottom, label_width, label_height, stroke=1, fill=0)

                # Draw the label
                try:
                    draw_label(
                        c,
                        x,
                        y_top,
                        sample_data['sku'],
                        sample_data['product'],
                        sample_data['display_price'],
                        label_width_inch,
                        label_height_inch,
                        config,
                        qr_dir
                    )
                    labels_drawn += 1
                except Exception as label_error:
                    frappe.log_error(f"Error drawing label at row {row}, col {col}: {str(label_error)}\n{frappe.get_traceback()}", "Label Draw Error")

        c.save()

        # Get the PDF data
        pdf_data = buffer.getvalue()
        buffer.close()

        # Convert PDF to image if PyMuPDF is available
        if has_pymupdf:
            try:
                # Open PDF from bytes
                pdf_document = fitz.open(stream=pdf_data, filetype="pdf")
                page = pdf_document[0]  # Get first page

                # Use higher zoom for small pages (< 3 inches in either dimension)
                # to ensure labels are clearly visible
                if page_width_inch < 3 or page_height_inch < 3:
                    zoom_factor = 4
                else:
                    zoom_factor = 2

                # Render page to image
                mat = fitz.Matrix(zoom_factor, zoom_factor)
                pix = page.get_pixmap(matrix=mat)

                # Convert to PNG
                img_data = pix.tobytes("png")
                pdf_document.close()

                # Convert to base64
                img_base64 = base64.b64encode(img_data).decode('utf-8')

                return {
                    "success": True,
                    "image_data": img_base64,
                    "image_type": "png",
                    "labels_drawn": labels_drawn,
                    "message": "Preview generated successfully"
                }
            except Exception as conv_error:
                frappe.log_error(f"PDF to image conversion error: {str(conv_error)}\n{frappe.get_traceback()}", "Label Preview Conversion Error")
                # Fall back to PDF
                pdf_base64 = base64.b64encode(pdf_data).decode('utf-8')
                return {
                    "success": True,
                    "pdf_data": pdf_base64,
                    "image_type": "pdf",
                    "message": f"Preview generated (conversion error: {str(conv_error)})"
                }
        else:
            # Fallback to PDF if conversion library not available
            pdf_base64 = base64.b64encode(pdf_data).decode('utf-8')
            return {
                "success": True,
                "pdf_data": pdf_base64,
                "image_type": "pdf",
                "message": "Preview generated (install PyMuPDF for image preview)"
            }

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Label Preview Error")
        return {
            "success": False,
            "message": str(e)
        }
