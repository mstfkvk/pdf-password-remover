function createPrintCopy() {
    var source = new PDFDocument(scriptArgs[0]);
    var password = JSON.parse(readline());
    if (!password || !source.authenticatePassword(password)) {
        return "wrong-password";
    }
    if (!source.hasPermission("print")) {
        return "owner-password-required";
    }

    var copy = new PDFDocument();
    var scale = (source.hasPermission("print-hq") ? 200 : 150) / 72;
    var transform = Matrix.scale(scale, scale);
    var count = source.countPages();
    for (var index = 0; index < count; ++index) {
        var page = source.loadPage(index);
        var bounds = page.getBounds();
        var width = bounds[2] - bounds[0];
        var height = bounds[3] - bounds[1];
        var pixels = page.toPixmap(transform, ColorSpace.DeviceRGB, false, true, "Print");
        var image = copy.addImage(new Image(pixels));
        var resources = {XObject: {PageImage: image}};
        var contents = "q " + width + " 0 0 " + height + " 0 0 cm /PageImage Do Q";
        var printedPage = copy.addPage([0, 0, width, height], 0, resources, contents);
        copy.insertPage(-1, printedPage);
    }

    copy.save(scriptArgs[1], "compress");
    return "saved";
}

print(createPrintCopy());
