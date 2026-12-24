package com.docplatform.backend.service;

import com.docplatform.backend.config.RabbitMQConfig;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.stereotype.Component;

/**
 * Sends a document id to the worker queue and waits for RabbitMQ to confirm it.
 * A failed send is logged, not thrown: the document stays PENDING and the
 * sweeper sends it again later.
 */
@Component
public class DocumentPublisher {

    private static final Logger log = LoggerFactory.getLogger(DocumentPublisher.class);
    private static final long CONFIRM_TIMEOUT_MS = 5_000;

    private final RabbitTemplate rabbitTemplate;

    public DocumentPublisher(RabbitTemplate rabbitTemplate) {
        this.rabbitTemplate = rabbitTemplate;
    }

    public boolean publish(long documentId) {
        try {
            // invoke() keeps both calls on one channel, which the confirm wait needs
            rabbitTemplate.invoke(ops -> {
                ops.convertAndSend(RabbitMQConfig.DOC_QUEUE, String.valueOf(documentId));
                ops.waitForConfirmsOrDie(CONFIRM_TIMEOUT_MS);
                return null;
            });
            return true;
        } catch (AmqpException e) {
            log.warn("Could not queue document {}, the sweeper will retry: {}", documentId, e.getMessage());
            return false;
        }
    }
}
