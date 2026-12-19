// Stage 2 - "Print Labels" button for ordering and receiving documents.
//
// Loaded through doctype_js in label_creator/hooks.py for:
//   Purchase Order, Purchase Receipt, Stock Entry, Consignor Dropoff, Item, Consignor Product
// Kept in the app repository (not a UI Client Script) so it is version controlled.
//
// Flow: click Print Labels -> server returns the document's rows (SKU, product,
// selling price, default qty) -> dialog lets staff edit quantities / prices and
// pick a Label Type (default: user/site default, else DYMO-30333 | S-14052) ->
// label_creator.api.print_buttons.generate_from_items builds the PDF with the
// existing label engine -> PDF opens in a new tab for printing at 100%.

frappe.provide("label_creator.print_labels");

(function () {
	const API = "label_creator.api.print_buttons";

	// Stock Entry: only receiving and transfers get the button (plan, Stage 2).
	const STOCK_ENTRY_TYPES = ["Material Receipt", "Material Transfer"];

	function esc(value) {
		return frappe.utils.escape_html(value == null ? "" : String(value));
	}

	function build_table(rows) {
		const body = rows
			.map(function (r, idx) {
				return (
					"<tr data-idx='" + idx + "'>" +
					"<td>" + esc(r.sku) + (r.source === "consignor_product" ? " <span class='text-muted small'>" + __("(consignor)") + "</span>" : "") + "</td>" +
					"<td>" + esc(r.product) + "</td>" +
					"<td style='width:90px'><input type='number' min='0' step='1' class='form-control input-sm lc-qty' value='" + esc(r.quantity) + "'></td>" +
					"<td style='width:100px'><input type='number' min='0' step='0.01' class='form-control input-sm lc-price' value='" + esc(r.display_price) + "'></td>" +
					"</tr>"
				);
			})
			.join("");
		return (
			"<div class='lc-print-labels'>" +
			"<table class='table table-bordered'>" +
			"<thead><tr><th>" + __("SKU") + "</th><th>" + __("Product") + "</th><th>" + __("Qty") + "</th><th>" + __("Price") + "</th></tr></thead>" +
			"<tbody>" + body + "</tbody></table>" +
			"<div class='text-muted small lc-total'></div>" +
			"</div>"
		);
	}

	function refresh_total(wrapper) {
		let total = 0;
		wrapper.find(".lc-qty").each(function () {
			total += Math.max(0, parseInt($(this).val(), 10) || 0);
		});
		wrapper.find(".lc-total").text(__("Total labels: {0}", [total]));
	}

	function open_dialog(frm, data) {
		const rows = data.rows || [];
		if (!rows.length) {
			frappe.msgprint({
				title: __("Print Labels"),
				message: __("No printable products found on this document."),
				indicator: "orange",
			});
			return;
		}

		const options = (data.label_types || []).map(function (lt) {
			return { label: lt.display_name || lt.name, value: lt.name };
		});

		const dialog = new frappe.ui.Dialog({
			title: __("Print Labels") + " - " + frm.doc.name,
			fields: [
				{
					fieldname: "label_type",
					fieldtype: "Select",
					label: __("Label Type"),
					options: options,
					default: data.default_label_type,
					reqd: 1,
				},
				{ fieldname: "rows_html", fieldtype: "HTML" },
			],
			primary_action_label: __("Generate PDF"),
			primary_action: function (values) {
				const wrapper = dialog.fields_dict.rows_html.$wrapper;
				const items = [];
				wrapper.find("tbody tr").each(function () {
					const r = rows[parseInt($(this).attr("data-idx"), 10)];
					items.push({
						sku: r.sku,
						product: r.product,
						quantity: parseInt($(this).find(".lc-qty").val(), 10) || 0,
						display_price: $(this).find(".lc-price").val(),
					});
				});
				if (!items.some(function (i) { return i.quantity > 0; })) {
					frappe.msgprint(__("Set at least one quantity above zero."));
					return;
				}
				// Open the tab synchronously so popup blockers allow it.
				const win = window.open("", "_blank");
				frappe.call({
					method: API + ".generate_from_items",
					args: {
						items_json: JSON.stringify(items),
						label_type: values.label_type,
						source: frm.doc.doctype.replace(/ /g, "_") + "_" + frm.doc.name,
					},
					freeze: true,
					freeze_message: __("Generating labels..."),
					callback: function (r) {
						const res = r.message || {};
						if (res.success && res.file_url) {
							if (win) {
								win.location.href = res.file_url;
							} else {
								window.open(res.file_url, "_blank");
							}
							frappe.show_alert({
								message: __("{0} labels generated. Print the PDF at 100% / actual size.", [res.total_labels]),
								indicator: "green",
							});
							dialog.hide();
						} else {
							if (win) win.close();
							frappe.msgprint(res.message || __("Could not generate labels."));
						}
					},
					error: function () {
						if (win) win.close();
					},
				});
			},
		});

		const wrapper = dialog.fields_dict.rows_html.$wrapper;
		wrapper.html(build_table(rows));
		if ((data.skipped || []).length) {
			wrapper.append(
				"<div class='text-warning small'>" +
					__("Skipped (not found): {0}", [esc(data.skipped.join(", "))]) +
					"</div>"
			);
		}
		wrapper.on("input", ".lc-qty", function () {
			refresh_total(wrapper);
		});
		refresh_total(wrapper);
		dialog.show();
	}

	label_creator.print_labels.open = function (frm) {
		frappe.call({
			method: API + ".get_label_rows_for_doc",
			args: { doctype: frm.doc.doctype, name: frm.doc.name },
			freeze: true,
			callback: function (r) {
				if (r.message && r.message.success) {
					open_dialog(frm, r.message);
				}
			},
		});
	};

	label_creator.print_labels.add_button = function (frm) {
		if (frm.is_new()) return;
		if (frm.doc.doctype === "Stock Entry") {
			const type = frm.doc.stock_entry_type || frm.doc.purpose;
			if (STOCK_ENTRY_TYPES.indexOf(type) === -1) return;
		}
		frm.add_custom_button(__("Print Labels"), function () {
			label_creator.print_labels.open(frm);
		});
	};

	["Purchase Order", "Purchase Receipt", "Stock Entry", "Consignor Dropoff", "Item", "Consignor Product"].forEach(
		function (doctype) {
			frappe.ui.form.on(doctype, {
				refresh: function (frm) {
					label_creator.print_labels.add_button(frm);
				},
			});
		}
	);
})();
