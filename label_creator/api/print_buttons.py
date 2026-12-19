# Copyright (c) 2026, Crafted Goods
# Stage 2 - Print Labels buttons on ordering and receiving documents.
#
# Adds one-click "Print Labels" support for Purchase Order, Purchase Receipt,
# Stock Entry (Material Receipt / Material Transfer) and Consignor Dropoff.
# The buttons themselves live in label_creator/public/js/print_labels_button.js
# (loaded through doctype_js in hooks.py, so nothing is stored as a UI-only
# Client Script). This module only reads documents and feeds the existing
# label_creator PDF engine (label_creator.utils.label_generator.create_labels_pdf),
# so Dymo labels are printed from the generated PDF at 100% / actual size.

import json
import os
import shutil
from datetime import datetime

import frappe
from frappe import _

from label_creator.api.labels import _item_display_price

# Fallback when neither the user nor the site has a default Label Type.
FALLBACK_LABEL_TYPE = "DYMO-30333 | S-14052"
DEFAULT_LABEL_TYPE_KEY = "label_creator_default_label_type"

# Hard cap so a typo (e.g. qty 100000) cannot generate a huge PDF.
MAX_LABELS_PER_RUN = 5000

# Per-DocType mapping: child table field, item field, quantity field.
# Quantity defaults follow the cutover plan: ordered / received / transferred /
# dropped-off qty.
SOURCE_DOCTYPES = {
	"Purchase Order": {"table": "items", "item": "item_code", "qty": "qty"},
	"Purchase Receipt": {"table": "items", "item": "item_code", "qty": "qty"},
	"Stock Entry": {"table": "items", "item": "item_code", "qty": "qty"},
	"Consignor Dropoff": {"table": "product_name", "item": "product_name", "qty": "quantity"},
	# Single-record sources (one label row per document).
	"Item": {"single": True},
	"Consignor Product": {"single": True},
}


def _to_int_qty(value, default=0):
	"""Round a document quantity to a whole label count (labels are physical units)."""
	try:
		qty = float(value or 0)
	except (TypeError, ValueError):
		return default
	qty = int(round(abs(qty)))
	return qty


def _format_price(value):
	try:
		return "{:.2f}".format(float(value or 0))
	except (TypeError, ValueError):
		return "0.00"


def _item_row(item_code, quantity):
	"""Label row for an ERP Item: SKU = item_code, price = selling price."""
	item = frappe.db.get_value("Item", item_code, ["item_code", "item_name", "disabled"], as_dict=True)
	if not item:
		return None
	return {
		"item_code": item.item_code,
		"sku": (item.item_code or "").strip().upper(),
		"product": (item.item_name or item.item_code or "").strip(),
		"display_price": _item_display_price(item.item_code),
		"quantity": quantity,
		"source": "item",
	}


def _consignor_product_row(product, quantity):
	"""Label row for a Consignor Product (Dropoff lines link to Consignor Product).

	Resolution order for the SKU printed / encoded in the QR:
	  1. the linked ERP Item (Consignor Product.item), if set and present;
	  2. the ERP Item whose item_code equals the Consignor Product name or product_sku;
	  3. otherwise the Consignor Product's own product_sku / name, with its
	     product_sell_price (old test products that never became Items).
	Price: ERP selling price when an Item is found, else product_sell_price.
	"""
	cp = frappe.db.get_value(
		"Consignor Product",
		product,
		["name", "item", "product_sku", "product_name"],
		as_dict=True,
	)
	if cp:
		for candidate in (cp.item, cp.name, cp.product_sku):
			if candidate and frappe.db.exists("Item", candidate):
				row = _item_row(candidate, quantity)
				if row:
					row["consignor_product"] = cp.name
					# Some consignment Items have no selling Item Price (label would
					# print 0.00). Fall back to the Consignor Product sell price.
					if float(row["display_price"] or 0) == 0:
						cp_price = frappe.db.get_value("Consignor Product", cp.name, "product_sell_price")
						if cp_price:
							row["display_price"] = _format_price(cp_price)
					return row
		price = frappe.db.get_value("Consignor Product", cp.name, "product_sell_price")
		return {
			"item_code": None,
			"consignor_product": cp.name,
			"sku": (cp.product_sku or cp.name or "").strip().upper(),
			"product": (cp.product_name or cp.name or "").strip(),
			"display_price": _format_price(price),
			"quantity": quantity,
			"source": "consignor_product",
		}
	# Line points straight at an Item (defensive: future Stage 3 data).
	if frappe.db.exists("Item", product):
		return _item_row(product, quantity)
	return None


def _default_label_type():
	"""User default > global default > DYMO-30333 | S-14052 > first Label Type."""
	candidates = [
		frappe.defaults.get_user_default(DEFAULT_LABEL_TYPE_KEY),
		frappe.db.get_default(DEFAULT_LABEL_TYPE_KEY),
		FALLBACK_LABEL_TYPE,
	]
	for candidate in candidates:
		if candidate and frappe.db.exists("Label Type", candidate):
			return candidate
	first = frappe.get_all("Label Type", pluck="name", order_by="label_type_name", limit=1)
	return first[0] if first else None


def _label_type_options():
	return frappe.get_all(
		"Label Type",
		fields=["name", "display_name"],
		order_by="display_name",
	)


@frappe.whitelist(allow_guest=False)
def get_label_rows_for_doc(doctype, name):
	"""Return the label rows (SKU, product, price, default qty) for one document.

	Used by the Print Labels dialog so staff can review and edit quantities
	before the PDF is generated. Read-only.
	"""
	if doctype not in SOURCE_DOCTYPES:
		frappe.throw(_("Print Labels is not supported for {0}.").format(doctype))
	if not frappe.has_permission(doctype, "read", doc=name):
		frappe.throw(_("Not permitted to read {0} {1}.").format(doctype, name), frappe.PermissionError)

	spec = SOURCE_DOCTYPES[doctype]
	doc = frappe.get_doc(doctype, name)
	rows, skipped = [], []

	if spec.get("single"):
		if doctype == "Item":
			row = _item_row(doc.name, 1)
		else:
			row = _consignor_product_row(doc.name, 1)
		if row:
			rows.append(row)
	else:
		for child in doc.get(spec["table"]) or []:
			ref = child.get(spec["item"])
			qty = _to_int_qty(child.get(spec["qty"]))
			if not ref:
				continue
			if doctype == "Consignor Dropoff":
				row = _consignor_product_row(ref, qty)
			else:
				row = _item_row(ref, qty)
			if not row:
				skipped.append(ref)
				continue
			row["doc_qty"] = child.get(spec["qty"])
			rows.append(row)

	return {
		"success": True,
		"doctype": doctype,
		"name": name,
		"rows": rows,
		"skipped": skipped,
		"total_labels": sum(r["quantity"] for r in rows),
		"default_label_type": _default_label_type(),
		"label_types": _label_type_options(),
	}


@frappe.whitelist(allow_guest=False)
def generate_from_items(items_json, label_type, source=None):
	"""Generate a label PDF from item rows instead of an uploaded CSV.

	items_json: JSON list of rows. Each row needs either
	  - "sku" (+ optional "product", "display_price"), or
	  - "item_code" (SKU, name and selling price are looked up from the Item),
	  plus "quantity" (labels to print for that row; rows with 0 are skipped).
	label_type: Label Type name (e.g. "DYMO-30333 | S-14052", "30299").
	source: optional text (e.g. "Purchase Receipt MAT-PRE-...") used in the file name.

	Uses the same PDF engine as the /label-creator CSV page. The output file gets
	a unique name so two users printing at the same time on the same day cannot
	overwrite each other's PDF (the CSV page names files by date only).
	"""
	from label_creator.utils.label_generator import create_labels_pdf

	if not label_type or not frappe.db.exists("Label Type", label_type):
		frappe.throw(_("Unknown Label Type: {0}").format(label_type))

	items = json.loads(items_json) if isinstance(items_json, str) else items_json
	if not isinstance(items, list) or not items:
		frappe.throw(_("No items to print."))

	rows = []
	for entry in items:
		qty = _to_int_qty(entry.get("quantity", entry.get("qty", 1)))
		if qty <= 0:
			continue
		sku = (entry.get("sku") or "").strip()
		product = (entry.get("product") or "").strip()
		price = entry.get("display_price", entry.get("price"))
		if not sku and entry.get("item_code"):
			base = _item_row(entry.get("item_code"), qty)
			if not base:
				continue
			sku, product = base["sku"], product or base["product"]
			price = base["display_price"] if price in (None, "") else price
		if not sku:
			continue
		rows.append(
			{
				"sku": sku.upper(),
				"product": product or sku,
				"display_price": _format_price(price),
				"quantity": qty,
			}
		)

	total = sum(r["quantity"] for r in rows)
	if not rows:
		frappe.throw(_("Nothing to print: every quantity is zero."))
	if total > MAX_LABELS_PER_RUN:
		frappe.throw(_("Too many labels ({0}). Maximum per run is {1}.").format(total, MAX_LABELS_PER_RUN))

	pdf_path = create_labels_pdf(rows, label_type)

	# Give the file a unique, traceable name.
	stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
	safe_source = "".join(c if c.isalnum() or c in "-_" else "_" for c in (source or "labels"))[:60]
	unique_name = "{0}_{1}_{2}.pdf".format(stamp, safe_source, frappe.generate_hash(length=6))
	unique_path = os.path.join(os.path.dirname(pdf_path), unique_name)
	shutil.move(pdf_path, unique_path)

	return {
		"success": True,
		"file_url": "/files/label_creator/{0}".format(unique_name),
		"filename": unique_name,
		"total_labels": total,
		"rows": rows,
		"label_type": label_type,
	}
