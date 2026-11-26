# Sources and licenses

Download Shelf is a new implementation under the MIT license. It uses
system-installed GTK 3, PyGObject, GLib/GIO, and GNOME Shell APIs; these system
libraries are not bundled in the extension archive.

The Downloads Indicator project by Dieg0Js was reviewed as a product reference:
https://github.com/Dieg0Js/gnome-downloads-indicator

Its official version 3 archive includes GPL version 3 license text, while its
JavaScript header states GPL version 2 or later. No source code, stylesheets,
or images from that extension are included or adapted here. Its menu does not
provide the external file drag-and-drop workflow needed by this project.

Implementation references:

- GTK drag and drop: https://docs.gtk.org/gtk3/method.Widget.drag_begin_with_coordinates.html
- URI transfer: https://docs.gtk.org/gtk3/method.SelectionData.set_uris.html
- MOVE completion: https://docs.gtk.org/gtk3/signal.Widget.drag-data-delete.html
- GNOME Shell extension development: https://gjs.guide/extensions/

Icons are loaded from the user's installed icon theme; no icon artwork is bundled.
