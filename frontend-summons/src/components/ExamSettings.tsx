import { examConfig } from '@/lib/examConfig'

const box = 'mt-1 block w-full border-[3px] border-ink bg-paper p-2 text-ink'

export default function ExamSettings() {
  const select = (label: string, key: 'difficulty' | 'question_type' | 'mode', options: [string, string][]) => (
    <label className="font-bold">{label}
      <select className={box} defaultValue={examConfig[key] ?? ''}
        onChange={(e) => Object.assign(examConfig, { [key]: e.target.value || null })}>
        {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </select>
    </label>
  )
  return (
    <div className="grid grid-cols-2 gap-3">
      <label className="font-bold">Questions (3–50)
        <input type="number" min={3} max={50} className={box} defaultValue={examConfig.question_count}
          onChange={(e) => { examConfig.question_count = Math.min(50, Math.max(3, Math.round(Number(e.target.value)) || 3)) }} />
      </label>
      {select('Difficulty', 'difficulty', [['', 'Any'], ['easy', 'Easy'], ['medium', 'Intermediate'], ['hard', 'Hard']])}
      {select('Type', 'question_type', [['mixed', 'Mixed'], ['implementation', 'Code implementation'], ['decisions', 'Engineering decisions']])}
      {select('Mode', 'mode', [['standard', 'Standard'], ['shuffle', 'Shuffle'], ['third_degree', 'Third Degree']])}
    </div>
  )
}
