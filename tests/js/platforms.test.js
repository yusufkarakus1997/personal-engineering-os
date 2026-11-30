'use strict';
// v0.5.0: platform descriptors (extension/lib/platforms.js).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const EXT = path.resolve(__dirname, '../../extension');
require(path.join(EXT, 'lib/platforms.js'));
const P = globalThis.ULT.Platforms;

const doc = (title, item) => ({ title, querySelector: () => (item ? { textContent: item } : null) });

test('detects platforms by host (subdomains included, look-alikes not)', () => {
  assert.equal(P.detect('https://www.udemy.com/course/x/learn/lecture/1').id, 'udemy');
  assert.equal(P.detect('https://acme.udemy.com/course/x/learn/lecture/1').id, 'udemy'); // Udemy Business
  assert.equal(P.detect('https://www.youtube.com/watch?v=dQw4w9WgXcQ').id, 'youtube');
  assert.equal(P.detect('https://www.coursera.org/learn/ml/lecture/abc12/intro').id, 'coursera');
  assert.equal(P.detect('https://notudemy.com/course/x/learn/lecture/1').id, 'web');
  assert.equal(P.detect('https://udemy.com.evil.example/x').id, 'web');
  assert.equal(P.detect('chrome-extension://abc/player.html').id, 'local');
  assert.equal(P.detect('file:///home/u/a.mp4'), null);
  assert.equal(P.detect('not a url'), null);
});

test('lesson identity per platform', () => {
  assert.deepEqual(P.meta('https://www.udemy.com/course/ros2-for-beginners/learn/lecture/48416219#overview', doc('Write a publisher | Udemy')),
    { platform: 'udemy', course_slug: 'ros2-for-beginners', lesson_id: '48416219',
      url_path: '/course/ros2-for-beginners/learn/lecture/48416219', lesson_title: 'Write a publisher' });
  const yt = P.meta('https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890&t=42s', doc('PID control explained - YouTube'));
  assert.deepEqual(yt, { platform: 'youtube', course_slug: 'PL1234567890', lesson_id: 'dQw4w9WgXcQ',
    url_path: '/watch?v=dQw4w9WgXcQ', lesson_title: 'PID control explained' });
  assert.equal(P.meta('https://www.youtube.com/feed/subscriptions', doc('')), null); // not a video page
  assert.equal(P.meta('https://www.youtube.com/watch?v=<script>', doc('')), null);
  assert.deepEqual(P.meta('https://www.coursera.org/learn/machine-learning/lecture/abc12/intro', doc('Intro | Coursera')),
    { platform: 'coursera', course_slug: 'machine-learning', lesson_id: 'abc12',
      url_path: '/learn/machine-learning/lecture/abc12', lesson_title: 'Intro' });
  const w = P.meta('https://lms.example.edu/video/42?lang=en', doc('Lecture 42'));
  assert.equal(w.platform, 'web');
  assert.equal(w.course_slug, 'lms.example.edu');
  assert.match(w.lesson_id, /^[0-9a-f]{8}$/);
  assert.equal(w.lesson_id, P.meta('https://lms.example.edu/video/42?lang=en', doc('')).lesson_id); // stable
  assert.notEqual(w.lesson_id, P.meta('https://lms.example.edu/video/43?lang=en', doc('')).lesson_id);
  assert.deepEqual(P.meta('chrome-extension://abc/player.html', doc(''), { localFile: { id: 'deadbeef', name: 'ders.mp4' } }),
    { platform: 'local', course_slug: 'local-files', lesson_id: 'deadbeef', url_path: null, lesson_title: 'ders.mp4' });
  assert.equal(P.meta('chrome-extension://abc/player.html', doc('')), null); // no file chosen yet
});

test('links back to a lesson at a time', () => {
  assert.equal(P.lessonUrl({ platform: 'udemy', url_path: '/course/x/learn/lecture/1' }, 65.7), 'https://www.udemy.com/course/x/learn/lecture/1?start=65');
  assert.equal(P.lessonUrl({ platform: 'youtube', url_path: '/watch?v=dQw4w9WgXcQ' }, 65), 'https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=65s');
  assert.equal(P.lessonUrl({ platform: 'coursera', url_path: '/learn/ml/lecture/abc12' }, 5), 'https://www.coursera.org/learn/ml/lecture/abc12');
  assert.equal(P.lessonUrl({ platform: 'web', course_slug: 'lms.example.edu', url_path: '/video/42' }, 5), 'https://lms.example.edu/video/42');
  assert.equal(P.lessonUrl({ platform: 'web', course_slug: '127.0.0.1:17842', url_path: '/v.html' }), 'http://127.0.0.1:17842/v.html');
  assert.equal(P.lessonUrl({ platform: 'web', course_slug: 'mock-course', url_path: '/course/mock-course/learn/lecture/1' }), null);
  assert.equal(P.lessonUrl({ platform: 'local', url_path: null }), null);
});

test('origin pattern the user can grant: one site, never <all_urls>, nothing for built-ins', () => {
  assert.equal(P.originPattern('https://www.youtube.com/watch?v=dQw4w9WgXcQ'), 'https://www.youtube.com/*');
  assert.equal(P.originPattern('http://lms.local:8080/v'), 'http://lms.local/*');
  assert.equal(P.originPattern('https://www.udemy.com/course/x/learn/lecture/1'), null);
  assert.equal(P.originPattern('chrome-extension://abc/player.html'), null);
  assert.equal(P.originPattern('file:///tmp/a.mp4'), null);
});
