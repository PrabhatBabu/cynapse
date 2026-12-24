package com.docplatform.backend.service;

import com.docplatform.backend.repository.DocumentRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.time.Instant;

/**
 * Sends documents that have been PENDING or PROCESSING for too long to the
 * queue again, e.g. because the original send failed or the message was lost.
 * Extra messages are harmless: the worker skips documents already COMPLETED.
 */
@Component
public class StuckDocumentSweeper {

    private static final Logger log = LoggerFactory.getLogger(StuckDocumentSweeper.class);

    private final DocumentRepository documentRepository;
    private final DocumentPublisher publisher;
    private final Duration pendingAfter;
    private final Duration processingAfter;

    public StuckDocumentSweeper(DocumentRepository documentRepository, DocumentPublisher publisher,
                                @Value("${docs.sweeper.pending-after:10m}") Duration pendingAfter,
                                @Value("${docs.sweeper.processing-after:30m}") Duration processingAfter) {
        this.documentRepository = documentRepository;
        this.publisher = publisher;
        this.pendingAfter = pendingAfter;
        this.processingAfter = processingAfter;
    }

    @Scheduled(initialDelayString = "${docs.sweeper.interval-ms:60000}",
               fixedDelayString = "${docs.sweeper.interval-ms:60000}")
    public void sweep() {
        try {
            republishStale("PENDING", pendingAfter);
            republishStale("PROCESSING", processingAfter);
        } catch (RuntimeException e) {
            // e.g. database down: try again on the next run
            log.warn("Sweeper run failed: {}", e.getMessage());
        }
    }

    private void republishStale(String status, Duration after) {
        Instant now = Instant.now();
        Instant cutoff = now.minus(after);
        for (Long id : documentRepository.findStaleIds(status, cutoff)) {
            // Resetting updatedAt first means each stuck document is sent at most
            // once per threshold period, and by only one backend instance
            if (documentRepository.touchIfStale(id, status, cutoff, now) == 1) {
                log.warn("Document {} stuck in {} for over {}, queueing it again", id, status, after);
                publisher.publish(id);
            }
        }
    }
}
