// SPDX-FileCopyrightText: 2026 Contributors to Chatterino <https://chatterino.com>
//
// SPDX-License-Identifier: MIT

#pragma once

#include "widgets/splits/SplitBanner.hpp"

#include <pajlada/signals/signalholder.hpp>
#include <QDateTime>
#include <QString>
#include <QTimer>

#include <vector>

class QLabel;
class QVBoxLayout;

namespace chatterino {

class KickChannel;
class PredictionOutcomeBar;
class DrawnButton;
struct KickPrediction;

class KickPredictionWidget final : public SplitBanner
{
    Q_OBJECT

public:
    explicit KickPredictionWidget(QWidget *parent = nullptr);

    // Pass nullptr to detach from any channel.
    void setChannel(KickChannel *channel);

protected:
    void scaleChangedEvent(float newScale) override;

private:
    void refresh();
    void tickCountdown();
    /// Rebuilds the outcome rows, reusing them when the outcomes themselves
    /// haven't changed so incoming votes don't cause flicker.
    void rebuildOutcomes(const std::vector<QString> &ids);
    void updateHeader();
    void dismissCurrent();

    KickChannel *channel_ = nullptr;
    pajlada::Signals::SignalHolder signalHolder_;

    QLabel *titleLabel_ = nullptr;
    DrawnButton *closeButton_ = nullptr;
    QVBoxLayout *outcomeBox_ = nullptr;
    std::vector<PredictionOutcomeBar *> outcomeBars_;
    std::vector<QString> outcomeIDs_;

    QTimer *countdownTimer_ = nullptr;
    QTimer *autoHideTimer_ = nullptr;

    /// Invalid when voting isn't open.
    QDateTime votingEndsAt_;
    QString dismissedID_;
};

}  // namespace chatterino
