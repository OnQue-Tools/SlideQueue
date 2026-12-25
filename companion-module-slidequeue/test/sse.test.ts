import { test } from 'node:test'
import assert from 'node:assert/strict'
import { SseParser } from '../src/sse.ts'

test('parses one complete event into its JSON payload', () => {
	const p = new SseParser()
	assert.deepEqual(p.push('data: {"type":"slide","slide":{"current":3,"count":9}}\n\n'), [
		{ type: 'slide', slide: { current: 3, count: 9 } },
	])
})

test('holds back an event until its blank line arrives', () => {
	const p = new SseParser()
	assert.deepEqual(p.push('data: {"type":"st'), [])
	assert.deepEqual(p.push('ate"}\n'), [])
	assert.deepEqual(p.push('\n'), [{ type: 'state' }])
})

test('returns every event in one chunk, in order', () => {
	const p = new SseParser()
	assert.deepEqual(p.push('data: {"n":1}\n\ndata: {"n":2}\n\n'), [{ n: 1 }, { n: 2 }])
})

test('ignores the keep-alive comment lines', () => {
	const p = new SseParser()
	assert.deepEqual(p.push(': ping\n\n'), [])
})

test('accepts CRLF line endings', () => {
	const p = new SseParser()
	assert.deepEqual(p.push('data: {"n":1}\r\n\r\n'), [{ n: 1 }])
})

test('skips an event whose data is not JSON and keeps going', () => {
	const p = new SseParser()
	assert.deepEqual(p.push('data: not json\n\ndata: {"n":2}\n\n'), [{ n: 2 }])
})

test('reset drops a half-received event', () => {
	const p = new SseParser()
	p.push('data: {"n":')
	p.reset()
	assert.deepEqual(p.push('data: {"n":5}\n\n'), [{ n: 5 }])
})
