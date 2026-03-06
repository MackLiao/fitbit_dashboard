import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import type { UserListItem } from "@/types";

const columnHelper = createColumnHelper<UserListItem>();

const columns = [
  columnHelper.accessor("username", { header: "Username" }),
  columnHelper.accessor("device_id", { header: "Device" }),
  columnHelper.accessor("trial_start_time", {
    header: "Trial Start",
    cell: (info) => info.getValue()?.split("T")[0] ?? "--",
  }),
  columnHelper.accessor("last_sync_time", {
    header: "Last Sync",
    cell: (info) => {
      const val = info.getValue();
      return val ? new Date(val).toLocaleString() : "--";
    },
  }),
  columnHelper.accessor("battery_level", {
    header: "Battery",
    cell: (info) => {
      const val = info.getValue();
      const battery = info.row.original.battery;
      if (val == null) return "--";
      return (
        <span className={val < 10 ? "font-medium text-red-600" : ""}>
          {battery} ({val}%)
        </span>
      );
    },
  }),
  columnHelper.accessor("steps", {
    header: "Steps",
    cell: (info) => info.getValue()?.toLocaleString() ?? "--",
  }),
  columnHelper.accessor("resting_heart_rate", {
    header: "Resting HR",
    cell: (info) => info.getValue() ?? "--",
  }),
  columnHelper.accessor("very_active_minutes", {
    header: "Active Min",
    cell: (info) => info.getValue() ?? "--",
  }),
  columnHelper.accessor("daily_check", {
    header: "Daily Check",
    cell: (info) => (info.getValue() ? "Yes" : "No"),
  }),
];

interface Props {
  data: UserListItem[];
  onTerminate?: (username: string) => void;
}

export function UserTable({ data, onTerminate }: Props) {
  const table = useReactTable({
    data,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div className="overflow-x-auto rounded-md border border-border">
      <table className="w-full text-sm">
        <thead className="bg-muted">
          {table.getHeaderGroups().map((hg) => (
            <tr key={hg.id}>
              {hg.headers.map((h) => (
                <th key={h.id} className="px-3 py-2 text-left font-medium">
                  {flexRender(h.column.columnDef.header, h.getContext())}
                </th>
              ))}
              {onTerminate && <th className="px-3 py-2 text-left font-medium">Actions</th>}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="border-t border-border">
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id} className="px-3 py-2">
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
              {onTerminate && (
                <td className="px-3 py-2">
                  <button
                    onClick={() => onTerminate(row.original.username)}
                    className="text-xs text-destructive hover:underline"
                  >
                    Terminate
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
