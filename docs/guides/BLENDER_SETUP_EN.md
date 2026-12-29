# Blender in Desktop

The Desktop Blender integration works with existing `.blend` files through the Python API (`bpy`) for scene inspection, rendering, and version snapshots. Blender is installed separately; Desktop does not download Blender or Python packages.

## Connect Blender

1. Open the **Blender** section in Desktop.
2. Select an existing `blender.exe` using the file picker and save its path. The path is stored in Desktop settings; the old `blender_path.txt` and CLI mode selector are no longer used.
3. Select a chat and action, then review the scene path and parameters. Each start and stop requires a separate confirmation. A vision model is needed only if you want to analyze returned images; the scene/render itself does not require vision.

To switch Blender versions, open the integration settings, choose another existing executable, and save it. Desktop checks basic path properties but does not download or install Blender.

## Work with a scene

Ask the agent to create a scene or provide a path to an existing `.blend`. Changes use the `blender` tool with the `python` action: the agent writes Python code for `bpy`, and the installed Blender runs it **in the background**. After a successful run, the core automatically saves a new `blender_scenes/<ID>/scene.blend` in the chat workspace and returns its exact path. Pass that path as `blend` for later `inspect`, `render`, or `final_render` calls; scene state is not kept in memory between Blender processes. The input file is not automatically overwritten.

Every Blender launch requires a **separate confirmation**. Before confirming, check the scene path and the full proposed Python code: it can read, change, or delete files and launch programs, including outside the chat folder. This is not a sandbox, and restoring a saved version cannot guarantee rollback of arbitrary Python code. If you decline or the confirmation times out, Blender is not launched.

## Viewpoint and camera atlas

A single `render` call processes the viewpoints selected by the agent and **all cameras in the scene**, then combines them into one PNG named `atlas.png`. Individual images are created temporarily inside the task and deleted after assembly. Labels `V01`, `V02`, and so on identify standard views; `C001`, `C002`, and so on identify cameras. The full mapping to scene camera names is returned in the output and saved beside the atlas in `atlas_labels.json`.

Standard views are `front`, `back`, `left`, `right`, `top`, `bottom`, `front_left`, `front_right`, `back_left`, and `back_right`. If no view list is provided, the defaults are `front,back,left,right,top`. If the scene has no geometry, standard views are skipped but scene cameras are still rendered. The agent may select views based on the task.

One render call uses one quality level:

1. **solid** — fast Workbench render with flat lighting and no shadows;
2. **eevee** — Eevee with scene materials and lighting;
3. **cycles** — Cycles, usually more resource-intensive.

Example: “Open `scene.blend` and create an Eevee atlas from the front, back, and top, including the scene cameras.” The result is saved in a separate `blender_renders/<ID>` folder inside the chat workspace. The scene is not saved during rendering. Atlas dimensions are limited to 1536 × 1536 pixels; with many cameras, individual frames will be smaller. An atlas can contain at most 256 views and cameras. If there are more, the operation reports an error instead of silently skipping cameras. An interrupted operation may not produce a finished atlas.

## Inspect model data without rendering

Ask the agent to “get scene data without rendering.” The `inspect` action opens the `.blend` in Blender and returns object counts by type and the numbers of vertices, edges, faces, and triangles. A full report of objects, materials, modifiers, and transforms is saved as `blender_reports/<ID>/scene.json`; a short summary is returned in chat.

Counts include **base meshes without applying modifiers**. The same mesh shared by two objects is counted twice. Instances and geometry produced by modifiers are not included. This is not a render, and the source `.blend` is not saved.

## Version snapshots and restore

Before a `python` action, the app automatically creates a byte-for-byte snapshot in `blender_versions/<ID>/snapshot.blend` of the **existing file supplied in the `blend` field**. If the copy fails, Blender is not launched with the code. After successful execution, a separate result is saved as `blender_scenes/<ID>/scene.blend`; its path is returned. A new scene has no source snapshot, but its successful result is still saved. `versions` lists snapshots of source files for this chat. You can also save an ordinary snapshot explicitly with the `snapshot` action. On request, `snapshot_packed` launches Blender, packs supported resources using Pack Resources, and saves the result as a separate version. The source `.blend` is not overwritten. This operation requires confirmation and may take extra disk space and time. Packed copies are marked in the version list.

To restore a version, the agent uses `restore` with its ID. The copy is checked using SHA-256, then written as a **new file** at `blender_restored/<ID>/restored.blend`. The source and later versions are not overwritten. The agent can continue working with the restored copy. Versions are not deleted automatically and use disk space.

A regular copy and the automatic pre-Python snapshot contain only the specified `.blend`; external textures, links, and other resources are not archived. A successful Python action's auto-saved result is a separate `.blend` created after the script. A packed version contains only resources Blender supports and can pack; missing files, unsupported resources, and linked-library dependencies may remain external. Check Blender's log and open the copy to verify it; packing does not guarantee a fully self-contained file. A packed snapshot captures resource state at packing time, not its earlier state, so create it **before** making changes. If code opens other files itself, no automatic snapshot of those files is created. Arbitrary Python can modify any file, so review code and make separate backups of important projects.

Blender runs with factory settings and automatic execution of scripts embedded in `.blend` files disabled. Some add-ons, drivers, and embedded scene scripts may not work. This renders a Blender scene; it is not an image generator or a connection to one.

Compatibility with a specific Blender version, GPU, materials, and complex scenes must be verified on your computer. Automated tests use a fake Blender process.
