frappe.ui.form.on('Brevo Settings', {
    refresh: function(frm) {
        frm.add_custom_button(__('Verbindung prüfen'), function() {
            frappe.call({
                method: 'erpnextswiss.erpnextswiss.brevo.test_connection',
                callback: function(r) {
                    if (r.message && r.message.success) {
                        frappe.msgprint(__('Brevo-Verbindung erfolgreich.'));
                    }
                }
            });
        });
    }
});
