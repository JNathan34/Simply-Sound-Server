import { expect, it } from 'vitest'
import { matchLocalAudio } from '../lib/localAudio'

const file = name => ({ name, size: 200 })
const rows = [{ position: 1, name: 'Night', artist: 'Sky' }, { position: 4, name: '朝' }]

it('keeps playlist positions across folders, track numbers, accents and selection order', () => {
  const a = file('02. SKY - Níght.flac')
  const b = file('朝.mp3')
  expect(matchLocalAudio(rows, [b, file('Night.mp3'), a, file('Other.ogg')]))
    .toEqual([{ row: rows[0], file: a }, { row: rows[1], file: b }])
})

it('skips ambiguous or reused originals', () => {
  expect(matchLocalAudio(rows, [file('Night.mp3'), file('Night.m4a')])).toEqual([])
  expect(matchLocalAudio([...rows, { name: 'Night', position: 7 }], [file('Night.wav')])).toEqual([])
})

it('excludes unsupported, empty, oversized and unrelated files', () => {
  expect(matchLocalAudio(rows, [file('Night.pdf'), file('Night Out.mp3'),
    { name: '朝.wav', size: 0 }, { name: 'Night.opus', size: 100663297 }])).toEqual([])
})
