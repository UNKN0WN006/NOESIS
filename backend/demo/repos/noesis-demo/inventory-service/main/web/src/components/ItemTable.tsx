import type { Item } from '../api/client'
import { formatQuantity } from '../lib/format'

export function ItemTable({ items }: { items: Item[] }) {
  return (
    <table>
      <tbody>
        {items.map((item) => (
          <tr key={item.id}>
            <td dangerouslySetInnerHTML={{ __html: item.name }} />
            <td>{formatQuantity(item.quantity)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
