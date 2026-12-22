import type { ReactNode } from "react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";

export type DataTableColumn<T> = {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  className?: string;
  headerClassName?: string;
};

type Props<T> = {
  columns: DataTableColumn<T>[];
  data: T[];
  rowKey: (row: T) => string;
  emptyMessage?: ReactNode;
  className?: string;
  /** Opening a row: double-click, or Enter once it has focus. */
  onRowOpen?: (row: T) => void;
};

export function DataTable<T>({
  columns,
  data,
  rowKey,
  emptyMessage = "Aucun résultat",
  className,
  onRowOpen,
}: Props<T>) {
  return (
    <div className={cn("w-full overflow-hidden rounded-md", className)}>
      <Table>
        <TableHeader>
          <TableRow>
            {columns.map((col) => (
              <TableHead key={col.key} className={col.headerClassName}>
                {col.header}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {data.length === 0 && (
            <TableRow>
              <TableCell
                colSpan={columns.length}
                className="text-center text-sm text-muted-foreground"
              >
                {emptyMessage}
              </TableCell>
            </TableRow>
          )}
          {data.map((row) => (
            <TableRow
              key={rowKey(row)}
              className={onRowOpen && "cursor-default select-none"}
              tabIndex={onRowOpen ? 0 : undefined}
              onDoubleClick={
                onRowOpen &&
                ((e) => {
                  // Not from a button or menu inside the row.
                  if (!(e.target as HTMLElement).closest("button, a"))
                    onRowOpen(row);
                })
              }
              onKeyDown={
                onRowOpen &&
                ((e) => {
                  if (e.key === "Enter" && e.target === e.currentTarget)
                    onRowOpen(row);
                })
              }
            >
              {columns.map((col) => (
                <TableCell key={col.key} className={col.className}>
                  {col.render(row)}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
