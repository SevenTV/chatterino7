// SPDX-FileCopyrightText: 2026 Contributors to Chatterino <https://chatterino.com>
//
// SPDX-License-Identifier: MIT

#include "singletons/helper/LoggingChannel.hpp"

#include "messages/Message.hpp"
#include "mocks/BaseApplication.hpp"
#include "singletons/Logging.hpp"
#include "singletons/Settings.hpp"
#include "Test.hpp"

#include <QDirIterator>
#include <QFile>
#include <QTemporaryDir>

#include <memory>

using namespace Qt::Literals;

namespace chatterino {

TEST(LoggingChannel, MissingReplyThreads)
{
    mock::BaseApplication app;
    QTemporaryDir dir;
    ASSERT_TRUE(dir.isValid());

    getSettings()->enableLogging = true;
    getSettings()->logPath = dir.path();
    getSettings()->logTimestampFormat = "Disable";

    Logging logging(app.settings);
    auto msg = std::make_shared<Message>();
    msg->loginName = u"tester"_s;
    msg->messageText = u"crashtest"_s;
    msg->flags.set(MessageFlag::ReplyMessage);
    logging.addMessage(u"channel"_s, msg, u"kick"_s, {});

    auto parent = std::make_shared<Message>();
    parent->loginName = u"someone"_s;

    auto msg2 = std::make_shared<Message>();
    msg2->loginName = u"tester"_s;
    msg2->messageText = u"crashtest"_s;
    msg2->replyParent = parent;
    msg2->flags.set(MessageFlag::ReplyMessage);
    logging.addMessage(u"channel"_s, msg2, u"kick"_s, {});

    QDirIterator it(dir.filePath("Kick/Channels/channel"), {"*.log"},
                    QDir::Files);
    ASSERT_TRUE(it.hasNext());
    QFile file(it.next());
    ASSERT_TRUE(file.open(QIODevice::ReadOnly));

    const auto lines = QString::fromUtf8(file.readAll()).split('\n');
    ASSERT_GE(lines.size(), 3);
    EXPECT_EQ(lines.at(1), u"tester: crashtest"_s);
    EXPECT_EQ(lines.at(2), u"tester: @someone crashtest"_s);
}

}  // namespace chatterino
