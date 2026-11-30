"use client";

import {
  BlockTypeSelect,
  BoldItalicUnderlineToggles,
  CreateLink,
  headingsPlugin,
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
  thematicBreakPlugin,
  toolbarPlugin,
  UndoRedo,
} from "@mdxeditor/editor";

export function MarkdownEditorImpl({
  value,
  onChange,
  placeholder,
  imageUploadHandler,
}: {
  value: string;
  onChange: (markdown: string) => void;
  placeholder?: string;
  imageUploadHandler?: (file: File) => Promise<string>;
}) {
  return (
    <MDXEditor
      markdown={value}
      onChange={onChange}
      placeholder={placeholder}
      className="rounded-md border bg-background [&_.mdxeditor-toolbar]:rounded-t-md"
      contentEditableClassName="min-h-40 max-w-none px-3 py-2 text-sm [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_h1]:text-lg [&_h1]:font-semibold [&_h2]:font-semibold [&_blockquote]:border-l-2 [&_blockquote]:pl-3"
      plugins={[
        headingsPlugin({ allowedHeadingLevels: [1, 2, 3] }),
        listsPlugin(),
        quotePlugin(),
        linkPlugin(),
        linkDialogPlugin(),
        thematicBreakPlugin(),
        imagePlugin(imageUploadHandler ? { imageUploadHandler } : {}),
        markdownShortcutPlugin(),
        toolbarPlugin({
          toolbarContents: () => (
            <>
              <UndoRedo />
              <BlockTypeSelect />
              <BoldItalicUnderlineToggles options={["Bold", "Italic"]} />
              <ListsToggle options={["bullet", "number"]} />
              <CreateLink />
              {imageUploadHandler && <InsertImage />}
              <InsertThematicBreak />
            </>
          ),
        }),
      ]}
    />
  );
}
