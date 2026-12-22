import { useEffect, useState } from 'react'
import { listItems, type Item } from '@/api/client'
import { ItemTable } from '@/components/ItemTable'

export function App() {
  const [items, setItems] = useState<Item[]>([])
  useEffect(() => { listItems().then(setItems) }, [])
  return <ItemTable items={items} />
}
