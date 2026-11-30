// Print Labels action on the Item list — opens Label Creator with selected items.
frappe.provide("frappe.listview_settings");

(function () {
	const existing = frappe.listview_settings["Item"] || {};
	const previous_onload = existing.onload;

	frappe.listview_settings["Item"] = Object.assign({}, existing, {
		onload: function (listview) {
			if (typeof previous_onload === "function") {
				previous_onload(listview);
			}

			listview.page.add_inner_button(__("Print Labels"), function () {
				const selected = listview.get_checked_items();
				if (!selected.length) {
					frappe.msgprint({
						title: __("Print Labels"),
						message: __("Select one or more items first."),
						indicator: "orange",
					});
					return;
				}
				const codes = selected
					.map(function (d) {
						return d.item_code || d.name;
					})
					.filter(Boolean);
				if (!codes.length) {
					frappe.msgprint(__("No item codes found on the selection."));
					return;
				}
				window.location.href =
					"/label-creator?items=" + encodeURIComponent(codes.join(","));
			});
		},
	});
})();
