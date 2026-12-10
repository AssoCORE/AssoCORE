"use client";

// Here rather than in the wrapper: the stylesheet then comes with the editor's
// chunk, instead of blocking the first paint of every page with a composer.
import "@mdxeditor/editor/style.css";

import {
  BlockTypeSelect,
  BoldItalicUnderlineToggles,
  CodeToggle,
  CreateLink,
  codeBlockPlugin,
  codeMirrorPlugin,
  DiffSourceToggleWrapper,
  diffSourcePlugin,
  headingsPlugin,
  InsertCodeBlock,
  InsertImage,
  InsertThematicBreak,
  imagePlugin,
  ListsToggle,
  linkDialogPlugin,
  linkPlugin,
  listsPlugin,
  MDXEditor,
  markdownShortcutPlugin,
  quotePlugin,
  Separator,
  thematicBreakPlugin,
  toolbarPlugin,
  UndoRedo,
} from "@mdxeditor/editor";
import { useState } from "react";

// The labels the toolbar and its dialogs show. Missing keys keep MDXEditor's English.
const FR: Record<string, string> = {
  "toolbar.undo": "Annuler {{shortcut}}",
  "toolbar.redo": "Rétablir {{shortcut}}",
  "toolbar.blockTypeSelect.placeholder": "Style",
  "toolbar.blockTypeSelect.selectBlockTypeTooltip": "Style du paragraphe",
  "toolbar.blockTypes.paragraph": "Paragraphe",
  "toolbar.blockTypes.heading": "Titre {{level}}",
  "toolbar.blockTypes.quote": "Citation",
  "toolbar.bold": "Gras",
  "toolbar.removeBold": "Retirer le gras",
  "toolbar.italic": "Italique",
  "toolbar.removeItalic": "Retirer l’italique",
  "toolbar.inlineCode": "Code",
  "toolbar.removeInlineCode": "Retirer le code",
  "toolbar.bulletedList": "Liste à puces",
  "toolbar.numberedList": "Liste numérotée",
  "toolbar.link": "Lien",
  "toolbar.image": "Image",
  "toolbar.codeBlock": "Bloc de code",
  "toolbar.thematicBreak": "Séparateur",
  "toolbar.richText": "Mise en forme",
  "toolbar.source": "Markdown",
  "toolbar.toggleGroup": "Groupe",
  "codeblock.delete": "Supprimer le bloc de code",
  "contentArea.editableMarkdown": "Texte modifiable",
  "createLink.url": "Adresse",
  "createLink.urlPlaceholder": "Coller une adresse",
  "createLink.text": "Texte du lien",
  "createLink.textTooltip": "Le texte affiché pour le lien",
  "createLink.title": "Titre du lien",
  "createLink.titleTooltip": "Affiché au survol",
  "createLink.saveTooltip": "Enregistrer le lien",
  "createLink.cancelTooltip": "Annuler",
  "linkPreview.edit": "Modifier le lien",
  "linkPreview.remove": "Retirer le lien",
  "linkPreview.copyToClipboard": "Copier",
  "linkPreview.copied": "Copié !",
  "dialog.close": "Fermer",
  "dialogControls.save": "Enregistrer",
  "dialogControls.cancel": "Annuler",
  "imageEditor.deleteImage": "Supprimer l’image",
  "imageEditor.editImage": "Modifier l’image",
  "uploadImage.dialogTitle": "Ajouter une image",
  "uploadImage.dialogDescription": "Envoyer une image depuis votre appareil.",
  "uploadImage.uploadInstructions": "Choisir une image :",
  "uploadImage.addViaUrlInstructions": "Ou depuis une adresse :",
  "uploadImage.autoCompletePlaceholder": "Adresse de l’image",
  "uploadImage.alt": "Description :",
  "uploadImage.title": "Titre :",
  "uploadImage.uploading": "Envoi de l’image…",
  "uploadImage.uploadError": "L’envoi a échoué. Réessayez.",
};

function translate(
  key: string,
  fallback: string,
  values?: Record<string, unknown>
) {
  const text = FR[key] ?? fallback;
  return text.replace(/\{\{(\w+)\}\}/g, (_, name) =>
    String(values?.[name] ?? "")
  );
}

export function MarkdownEditorImpl({
  value,
  onChange,
  placeholder,
  imageUploadHandler,
  imagePreviewHandler,
}: {
  value: string;
  onChange: (markdown: string) => void;
  placeholder?: string;
  imageUploadHandler?: (file: File) => Promise<string>;
  imagePreviewHandler?: (src: string) => Promise<string>;
}) {
  // Menus and dialogs open here rather than in <body>: inside a Sheet or a
  // Dialog, Radix makes everything outside the panel unclickable.
  const [overlay, setOverlay] = useState<HTMLDivElement | null>(null);

  return (
    // min-w-0: in a dialog's grid the editor would otherwise widen the panel to
    // fit its toolbar on one line.
    <div className="relative min-w-0">
      <MDXEditor
        markdown={value}
        onChange={onChange}
        placeholder={placeholder}
        translation={translate}
        overlayContainer={overlay}
        className="rounded-md border bg-background [&_.mdxeditor-toolbar]:flex-wrap [&_.mdxeditor-toolbar]:rounded-t-md"
        contentEditableClassName="min-h-40 max-w-none px-3 py-2 text-sm text-foreground [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_h1]:text-lg [&_h1]:font-semibold [&_h2]:font-semibold [&_blockquote]:border-l-2 [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground [&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:font-mono [&_code]:text-xs"
        plugins={[
          headingsPlugin({ allowedHeadingLevels: [1, 2, 3] }),
          listsPlugin(),
          quotePlugin(),
          linkPlugin(),
          linkDialogPlugin(),
          thematicBreakPlugin(),
          codeBlockPlugin({ defaultCodeBlockLanguage: "" }),
          codeMirrorPlugin({ codeBlockLanguages: { "": "Texte" } }),
          // Resizing writes an HTML <img>, which CommonMark-only rendering drops.
          imagePlugin({
            imageUploadHandler,
            imagePreviewHandler,
            disableImageResize: true,
          }),
          markdownShortcutPlugin(),
          // The Markdown view shows the text as it is stored.
          diffSourcePlugin({ viewMode: "rich-text" }),
          toolbarPlugin({
            toolbarContents: () => (
              <DiffSourceToggleWrapper options={["rich-text", "source"]}>
                <UndoRedo />
                <Separator />
                <BlockTypeSelect />
                <BoldItalicUnderlineToggles options={["Bold", "Italic"]} />
                <CodeToggle />
                <Separator />
                <ListsToggle options={["bullet", "number"]} />
                <CreateLink />
                {imageUploadHandler && <InsertImage />}
                <InsertCodeBlock />
                <InsertThematicBreak />
              </DiffSourceToggleWrapper>
            ),
          }),
        ]}
      />
      <div ref={setOverlay} className="absolute top-0 left-0 z-50" />
    </div>
  );
}
