function exportLegacyPdf() {
    var pdf = new PDFDocument(scriptArgs[0]);
    var password = JSON.parse(readline());
    var authentication = password && pdf.authenticatePassword(password);
    if (!authentication) {
        return "wrong-password";
    }

    var permissions = ["print", "print-hq", "edit", "copy", "annotate", "form", "accessibility", "assemble"];
    if (!(authentication & 4) && !permissions.every(function (permission) {
        return pdf.hasPermission(permission);
    })) {
        if (pdf.hasPermission("print")) {
            return "print-copy-available";
        }
        return "owner-password-required";
    }

    pdf.save(scriptArgs[1], "decrypt");
    return "saved";
}

print(exportLegacyPdf());
