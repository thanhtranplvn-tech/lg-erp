import sqlite3
import unittest
from contextlib import closing

from auth import add_user, initialize_auth
from avatars import initialize_avatars
from community import comment_notice_summary, feed_markup, initialize_community, read_comment_notices, update_feed


class CommunityCommentsTest(unittest.TestCase):
    def test_threads_mentions_and_owned_changes(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('PRAGMA foreign_keys = ON')
            initialize_auth(db)
            initialize_avatars(db)
            initialize_community(db)
            for username in ('author', 'reader', 'person.name', 'other'):
                add_user(db, username, 'community-test-only')
            add_user(db, 'pending-user', 'community-test-only', active=False)
            update_feed(db, 'author', 'post', {'body': 'Bài đăng'})
            update_feed(db, 'reader', 'comment', {'post': '1', 'body': '🙂 <b>Xin chào</b> @Person.Name. @pending-user'})
            self.assertEqual(comment_notice_summary(db, 'author')[0], 1)
            self.assertEqual(comment_notice_summary(db, 'person.name')[0], 1)
            self.assertEqual(comment_notice_summary(db, 'pending-user')[0], 0)
            self.assertEqual(comment_notice_summary(db, 'reader')[0], 0)
            self.assertEqual(comment_notice_summary(db, 'other')[0], 0)

            for kwargs in ({}, {'person': 'author'}, {'embedded': True}):
                feed = feed_markup(db, 'reader', 'csrf', **kwargs)
                self.assertIn('Bình luận · 1', feed)
                self.assertIn('/community/posts/1#comments', feed)
                self.assertNotIn('Xin chào', feed)
            detail = feed_markup(db, 'reader', 'csrf', post_id=1)
            self.assertIn('🙂 &lt;b&gt;Xin chào&lt;/b&gt;', detail)
            self.assertIn('class="community-comment-controls"', detail)

            read_comment_notices(db, 'author', post_id=1)
            self.assertEqual(comment_notice_summary(db, 'author')[0], 0)
            self.assertEqual(comment_notice_summary(db, 'person.name')[0], 1)
            update_feed(db, 'author', 'comment', {'post': '1', 'parent': '1', 'body': 'Trả lời'})
            self.assertEqual(comment_notice_summary(db, 'reader')[0], 1)
            with self.assertRaises(ValueError):
                update_feed(db, 'reader', 'comment', {'post': '1', 'parent': '2', 'body': 'Quá một cấp'})
            with self.assertRaises(PermissionError):
                update_feed(db, 'other', 'comment_edit', {'post': '1', 'comment': '1', 'body': 'sửa'})
            with self.assertRaises(PermissionError):
                update_feed(db, 'other', 'comment_delete', {'post': '1', 'comment': '1'})
            update_feed(db, 'reader', 'comment_edit', {'post': '1', 'comment': '1', 'body': 'Bình luận đã sửa @other'})
            self.assertEqual(comment_notice_summary(db, 'author')[0], 0)
            self.assertEqual(comment_notice_summary(db, 'other')[0], 1)
            self.assertIn('Bình luận đã sửa', feed_markup(db, 'reader', 'csrf', post_id=1))
            update_feed(db, 'reader', 'comment_delete', {'post': '1', 'comment': '1'})
            detail = feed_markup(db, 'reader', 'csrf', post_id=1)
            self.assertIn('Bình luận đã xóa', detail)
            self.assertIn('Trả lời', detail)
            self.assertNotIn('Bình luận đã sửa', detail)
            self.assertEqual(comment_notice_summary(db, 'other')[0], 0)
            self.assertIn('Bình luận · 1', feed_markup(db, 'author', 'csrf'))

            update_feed(db, 'author', 'delete', {'post': '1'})
            self.assertEqual(comment_notice_summary(db, 'reader')[0], 0)
            with self.assertRaises(LookupError):
                feed_markup(db, 'reader', 'csrf', post_id=1)
